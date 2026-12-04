"""Oracle: Pantheon AI Ecosystem's own text service, in front of whatever engine generates the text.

Oracle's own API (TEXT_SERVICE_PLAN.md D-13):

    POST /v1/completions, /v1/chat/completions   OpenAI-shaped, with KoboldCPP's names for the
                                                 extensions (rep_pen, dry_*, grammar, genkey, ...)
    GET  /oracle/v1/capabilities                 what the current engine can do
    POST /oracle/v1/abort        {"genkey"}      stop that request's generation
    POST /oracle/v1/tokencount   {"text"}        -> {"tokens", "exact"}
    POST /oracle/v1/reload                       re-read oracle.env (only from inside the container)
    GET  /health                                 200 while Oracle serves: {"engine", "route", "engine_up"}

With the KoboldCPP engine every other path (KoboldCPP's own /api/..., its web page) is passed
through byte for byte, so apps written for KoboldCPP keep working unchanged.

Standard library only (D-5): it runs on a stock python image with this file mounted read-only.

Settings, from $ORACLE_ENV_FILE (oracle.env, written by `stack`, parsed and never sourced) when it
exists, else from the environment:
    ORACLE_ROUTE        local | halo                    (reported, and decides `where`)
    ORACLE_KOBOLD_URL   http://koboldcpp-local:5001     the KoboldCPP engine's address
    ORACLE_PORT         5001                            environment only
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

VERSION = "0.1.0"
SETTINGS = ("ORACLE_ROUTE", "ORACLE_KOBOLD_URL")
DEFAULTS = {"ORACLE_ROUTE": "local", "ORACLE_KOBOLD_URL": "http://koboldcpp-local:5001"}
# Hop-by-hop headers (RFC 9110 7.6.1) and the framing headers this process sets itself.
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection",
       "te", "trailer", "trailers", "transfer-encoding", "upgrade", "content-length", "host"}
CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 3600.0        # the router's own proxy_read_timeout: a long generation is normal
PROBE_TIMEOUT = 3.0
PROBE_CACHE = 2.0            # seconds a health probe's answer is reused (health is polled)
CHUNK = 65536


def log(msg: str) -> None:
    print(f"oracle: {msg}", file=sys.stderr, flush=True)


# ---- settings -------------------------------------------------------------------------------

def parse_env_file(path: str) -> dict:
    """KEY=value lines; quotes stripped; anything else ignored. Never sourced."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                out[m.group(1)] = m.group(2).strip("\"'")
    return out


def load_settings(environ=os.environ) -> dict:
    s = dict(DEFAULTS)
    s.update({k: environ[k] for k in SETTINGS if environ.get(k)})
    path = environ.get("ORACLE_ENV_FILE")
    if path and os.path.exists(path):
        s.update({k: v for k, v in parse_env_file(path).items() if k in SETTINGS and v})
    if s["ORACLE_ROUTE"] not in ("local", "halo"):
        raise ValueError(f"ORACLE_ROUTE must be local or halo, not {s['ORACLE_ROUTE']!r}")
    u = urllib.parse.urlsplit(s["ORACLE_KOBOLD_URL"])
    if u.scheme != "http" or not u.hostname:
        raise ValueError(f"ORACLE_KOBOLD_URL must be http://host:port, not {s['ORACLE_KOBOLD_URL']!r}")
    return s


# ---- engines --------------------------------------------------------------------------------

class EngineDown(Exception):
    """The engine didn't answer: a 502 for the caller, with this message."""


class KoboldEngine:
    """KoboldCPP, on this machine or another. Its OpenAI-shaped endpoints take every KoboldCPP
    sampler, `grammar` included (checked against 1.111.2), so Oracle's own /v1/* goes straight
    through; the one fix is `sampler_seed`, which those endpoints overwrite from `seed`."""

    name = "koboldcpp"
    features = {"grammar": True, "json_schema": True, "seed": True, "dry": True, "xtc": True,
                "prompt_cache": True, "raw_completions": True, "tokencount": "exact"}

    def __init__(self, url: str, route: str):
        u = urllib.parse.urlsplit(url)
        self.url, self.route = url.rstrip("/"), route
        self.host, self.port = u.hostname, u.port or 80
        self._probe = (0.0, None)          # (when, (model, context) or None)
        self._probe_lock = threading.Lock()

    def connect(self, timeout: float = READ_TIMEOUT) -> http.client.HTTPConnection:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=CONNECT_TIMEOUT)
        try:
            conn.connect()
        except OSError as exc:
            conn.close()
            raise EngineDown(f"koboldcpp at {self.url} is not answering ({type(exc).__name__})") from None
        conn.sock.settimeout(timeout)
        return conn

    def call(self, method: str, path: str, payload: Optional[dict] = None,
             timeout: float = PROBE_TIMEOUT):
        """A small JSON request to the engine: (status, decoded body or None)."""
        conn = self.connect(timeout)
        try:
            body = None if payload is None else json.dumps(payload).encode()
            conn.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
            resp = conn.getresponse()
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, None
        except OSError as exc:
            raise EngineDown(f"koboldcpp at {self.url} did not answer ({type(exc).__name__})") from None
        finally:
            conn.close()

    def probe(self):
        """(model, context) while a model is loaded, else None. Cached for PROBE_CACHE seconds."""
        with self._probe_lock:
            when, value = self._probe
            if time.monotonic() - when < PROBE_CACHE:
                return value
            value = None
            try:
                st, d = self.call("GET", "/api/v1/model")
                model = (d or {}).get("result") if st == 200 else None
                model = re.sub(r"^koboldcpp/", "", model or "")
                if model and model != "inactive":
                    st, d = self.call("GET", "/api/extra/true_max_context_length")
                    ctx = (d or {}).get("value") if st == 200 else None
                    value = (model, ctx if isinstance(ctx, int) else None)
            except EngineDown:
                pass
            self._probe = (time.monotonic(), value)
            return value

    def capabilities(self) -> dict:
        p = self.probe()
        return {"engine": self.name, "where": self.route, "model": p[0] if p else None,
                "context": p[1] if p else None, "leaves_machine": False, "engine_up": p is not None,
                "features": dict(self.features)}

    def tokencount(self, text: str) -> dict:
        st, d = self.call("POST", "/api/extra/tokencount", {"prompt": text}, timeout=30)
        if st != 200 or not isinstance((d or {}).get("value"), int):
            raise EngineDown(f"koboldcpp could not count tokens (HTTP {st})")
        return {"tokens": d["value"], "exact": True}

    def abort(self, genkey: str) -> dict:
        st, d = self.call("POST", "/api/extra/abort", {"genkey": genkey})
        return {"success": bool(st == 200 and (d or {}).get("success"))}

    @staticmethod
    def adjust(path: str, body: bytes) -> tuple[bytes, list]:
        """Oracle's own /v1/*: (body to send, fields dropped). KoboldCPP's OpenAI endpoints set
        `sampler_seed` from `seed`, so a request that gives only `sampler_seed` gets it as `seed`."""
        if path.split("?")[0] not in ("/v1/completions", "/v1/chat/completions") or b"sampler_seed" not in body:
            return body, []
        try:
            d = json.loads(body)
        except ValueError:
            return body, []
        if isinstance(d, dict) and "sampler_seed" in d and "seed" not in d:
            d["seed"] = d["sampler_seed"]
            return json.dumps(d).encode(), []
        return body, []


# ---- HTTP -----------------------------------------------------------------------------------

class Oracle:
    """The settings and the current engine; `reload` swaps both at once."""

    def __init__(self, environ=os.environ):
        self.environ = environ
        self.lock = threading.Lock()
        self.reload()

    def reload(self) -> dict:
        s = load_settings(self.environ)
        engine = KoboldEngine(s["ORACLE_KOBOLD_URL"], s["ORACLE_ROUTE"])
        with self.lock:
            self.settings, self.engine = s, engine
        log(f"engine koboldcpp at {engine.url} (route {engine.route})")
        return {"engine": engine.name, "route": engine.route, "url": engine.url}


def local_peer(addr: str) -> bool:
    return addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def make_handler(oracle: Oracle):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = f"Oracle/{VERSION}"

        def log_message(self, fmt, *args):     # no access log: health is polled every few seconds
            if os.environ.get("ORACLE_DEBUG"):
                log(fmt % args)

        # -- small helpers --
        def _json(self, status: int, payload: dict, extra: Optional[dict] = None) -> None:
            body = (json.dumps(payload) + "\n").encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> bytes:
            if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                out = bytearray()
                while True:
                    size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                    if size == 0:
                        while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                            pass                     # trailers
                        return bytes(out)
                    out += self.rfile.read(size)
                    self.rfile.readline()            # the CRLF after each chunk
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n > 0 else b""

        def _json_body(self) -> dict:
            try:
                d = json.loads(self._body() or b"{}")
            except ValueError:
                d = None
            return d if isinstance(d, dict) else {}

        # -- dispatch --
        def do_GET(self):
            self._route()

        def do_POST(self):
            self._route()

        def do_PUT(self):
            self._route()

        def do_DELETE(self):
            self._route()

        def do_HEAD(self):
            self._route()

        def do_OPTIONS(self):
            self._route()

        def _route(self) -> None:
            engine = oracle.engine
            path = self.path.split("?")[0]
            try:
                if path == "/health" and self.command == "GET":
                    cap = engine.capabilities()
                    return self._json(200, {"engine": engine.name, "route": engine.route,
                                            "engine_up": cap["engine_up"], "version": VERSION})
                if path == "/oracle/v1/capabilities" and self.command == "GET":
                    return self._json(200, engine.capabilities())
                if path == "/oracle/v1/tokencount" and self.command == "POST":
                    text = self._json_body().get("text")
                    if not isinstance(text, str):
                        return self._json(400, {"error": "text must be a string"})
                    return self._json(200, engine.tokencount(text))
                if path == "/oracle/v1/abort" and self.command == "POST":
                    genkey = self._json_body().get("genkey")
                    if not isinstance(genkey, str) or not genkey:
                        return self._json(400, {"error": "genkey must be a non-empty string"})
                    return self._json(200, engine.abort(genkey))
                if path == "/oracle/v1/reload" and self.command == "POST":
                    self._body()
                    if not local_peer(self.client_address[0]):
                        return self._json(403, {"error": "reload is accepted only from inside Oracle's container"})
                    try:
                        return self._json(200, oracle.reload())
                    except (OSError, ValueError) as exc:
                        return self._json(400, {"error": f"settings not changed: {exc}"})
                if path.startswith("/oracle/"):
                    return self._json(404, {"error": f"no such Oracle endpoint: {self.command} {path}"})
                return self._forward(engine)
            except EngineDown as exc:
                return self._json(502, {"error": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def _forward(self, engine: KoboldEngine) -> None:
            """Pass the request to the engine and its reply back, streamed as it arrives."""
            body = self._body()
            body, dropped = engine.adjust(self.path, body)
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            headers["Host"] = f"{engine.host}:{engine.port}"
            if body or self.command not in ("GET", "HEAD", "DELETE", "OPTIONS"):
                headers["Content-Length"] = str(len(body))
            conn = engine.connect()
            genkey = None
            if b"genkey" in body:
                try:
                    genkey = json.loads(body).get("genkey")
                except (ValueError, AttributeError):
                    genkey = None
            try:
                try:
                    conn.request(self.command, self.path, body=body or None, headers=headers)
                    resp = conn.getresponse()
                except OSError as exc:
                    raise EngineDown(f"koboldcpp at {engine.url} did not answer ({type(exc).__name__})") from None
                length = resp.getheader("Content-Length")
                self.send_response(resp.status, resp.reason)
                for k, v in resp.getheaders():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                if dropped:
                    self.send_header("X-Oracle-Dropped", ",".join(dropped))
                chunked = length is None and self.command != "HEAD" and resp.status not in (204, 304)
                if chunked:
                    self.send_header("Transfer-Encoding", "chunked")
                elif length is not None:
                    self.send_header("Content-Length", length)
                self.end_headers()
                if self.command == "HEAD":
                    return
                try:
                    while True:
                        data = resp.read1(CHUNK)
                        if not data:
                            break
                        if chunked:
                            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                        else:
                            self.wfile.write(data)
                        self.wfile.flush()
                    if chunked:
                        self.wfile.write(b"0\r\n\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    # The caller went away mid-reply: stop the generation, not just the relay.
                    self.close_connection = True
                    if isinstance(genkey, str) and genkey:
                        try:
                            engine.abort(genkey)
                        except EngineDown:
                            pass
                except OSError:
                    self.close_connection = True     # the engine went away mid-reply
            finally:
                conn.close()

    return Handler


def make_server(oracle: Oracle, host: str = "0.0.0.0", port: int = 5001) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(oracle))
    server.daemon_threads = True
    return server


def main() -> None:
    oracle = Oracle()
    port = int(os.environ.get("ORACLE_PORT", "5001"))
    server = make_server(oracle, port=port)
    # As a container's first process Python gets no default SIGTERM handler, so `podman stop`
    # (stack down) would wait out its timeout and kill it.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log(f"Oracle {VERSION} listening on :{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
