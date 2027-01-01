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
    ORACLE_ROUTE        local | halo | openrouter       (reported, and picks the engine)
    ORACLE_KOBOLD_URL   http://koboldcpp-local:5001     the KoboldCPP engine's address
    ORACLE_OPENROUTER_MODEL / _FALLBACK / _DATA         the hosted engine's model, fallback (D-34),
                                                        privacy (D-7: data deny)
    ORACLE_MAX_CONTEXT  32768                           ceiling for hosted models (D-11)
    ORACLE_KEY_DIR      /run/secrets                    where the provider's key file lives
                                                        (D-8: `<provider>-key`, a podman secret)
    ORACLE_PORT         5001                            environment only
    ORACLE_<PROVIDER>_URL                               environment only: the tests' override (D-39
                                                        says a web address never comes from a setting)

With a hosted engine (D-37) Oracle translates KoboldCPP's requests into the provider's (D-11),
translates replies and streams back, refuses what the provider cannot honour with 422, and turns
its errors into 502 with a message a person can act on (D-12). Health asks about the key (D-36).
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import socket
import struct
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

VERSION = "0.1.0"
SETTINGS = ("ORACLE_ROUTE", "ORACLE_KOBOLD_URL", "ORACLE_MAX_CONTEXT", "ORACLE_KEY_DIR",
            "ORACLE_OPENROUTER_MODEL", "ORACLE_OPENROUTER_FALLBACK", "ORACLE_OPENROUTER_DATA")
PROVIDER_SETTING = re.compile(r"^ORACLE_[A-Z0-9]+_(MODEL|FALLBACK|DATA)$")


def is_setting(name: str) -> bool:
    return name in SETTINGS or PROVIDER_SETTING.match(name) is not None
DEFAULTS = {"ORACLE_ROUTE": "local", "ORACLE_KOBOLD_URL": "http://koboldcpp-local:5001",
            "ORACLE_KEY_DIR": "/run/secrets", "ORACLE_OPENROUTER_DATA": "deny"}
# ORACLE_MAX_CONTEXT has no default: it is a CEILING, and 32768 was the local model's
# value, not a hosted model's. A hosted engine serves the model's own context_length
# (D-35's endpoints listing) unless the ceiling is set explicitly.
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
    s.update({k: environ[k] for k in environ if is_setting(k) and environ.get(k)})
    path = environ.get("ORACLE_ENV_FILE")
    if path and os.path.exists(path):
        s.update({k: v for k, v in parse_env_file(path).items() if is_setting(k) and v})
    route = s["ORACLE_ROUTE"]
    if route not in ("local", "halo") and route not in PROVIDERS:
        names = ", ".join(sorted(("local", "halo") + tuple(PROVIDERS)))
        raise ValueError(f"ORACLE_ROUTE must be one of {names}, not {route!r}")
    if route in ("local", "halo"):
        u = urllib.parse.urlsplit(s["ORACLE_KOBOLD_URL"])
        if u.scheme != "http" or not u.hostname:
            raise ValueError(f"ORACLE_KOBOLD_URL must be http://host:port, not {s['ORACLE_KOBOLD_URL']!r}")
    if s["ORACLE_OPENROUTER_DATA"] not in ("deny", "allow"):
        raise ValueError(f"ORACLE_OPENROUTER_DATA must be deny or allow, not {s['ORACLE_OPENROUTER_DATA']!r}")
    if s.get("ORACLE_MAX_CONTEXT"):
        try:
            int(s["ORACLE_MAX_CONTEXT"])
        except ValueError:
            raise ValueError(f"ORACLE_MAX_CONTEXT must be a number, not {s['ORACLE_MAX_CONTEXT']!r}") from None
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


# ---- hosted providers -----------------------------------------------------------------------

HEALTH_TTL = 300.0                # D-36: a health answer is at most 5 minutes old
HOSTED_CONNECT_TIMEOUT = 10.0     # D-12: connect 10 s, first byte 120 s, 60 s idle in a stream
HOSTED_FIRST_BYTE_TIMEOUT = 120.0
HOSTED_STREAM_IDLE_TIMEOUT = 60.0

# D-11: KoboldCPP's field names -> the provider's; anything else is dropped (logged once per
# name per process, and listed in X-Oracle-Dropped).
RENAME = {"max_length": "max_tokens", "stop_sequence": "stop",
          "rep_pen": "repetition_penalty", "sampler_seed": "seed"}
# D-11's pass-as-is list. prompt/messages/stream are structural and always sent; the samplers are
# gated by the model's supported_parameters when its endpoints listing could be read (D-35).
PASSED = ("temperature", "top_p", "top_k", "min_p", "top_a", "presence_penalty",
          "frequency_penalty", "stop", "max_tokens", "seed", "stream", "messages",
          "repetition_penalty")
GATED = ("temperature", "top_p", "top_k", "min_p", "top_a", "presence_penalty",
         "frequency_penalty", "stop", "max_tokens", "seed", "repetition_penalty")
# D-11: where each incoming path goes, and the body field that carries the text.
TRANSLATED = {"/api/v1/generate": ("/completions", "prompt"),
              "/api/extra/generate/stream": ("/completions", "prompt"),
              "/v1/completions": ("/completions", "prompt"),
              "/v1/chat/completions": ("/chat/completions", "messages")}


def _openrouter_params(engine: "HostedEngine"):
    """D-35: the model's context and supported samplers from its endpoints listing, or None."""
    st, d = engine.call("GET", f"/models/{engine.model}/endpoints")
    if st != 200:
        return None
    endpoints = ((d or {}).get("data") or {}).get("endpoints") or []
    if not endpoints:
        return None
    return endpoints[0].get("context_length"), endpoints[0].get("supported_parameters")


def _openrouter_health(engine: "HostedEngine") -> Optional[str]:
    """D-36: health asks about the key, not only the model. None while up, else the reason."""
    st, d = engine.call("GET", "/key")
    if st in (401, 403):
        return f"{engine.name} rejected the key (HTTP {st})"
    remaining = ((d or {}).get("data") or {}).get("limit_remaining")
    if isinstance(remaining, (int, float)) and remaining <= 0:
        return f"{engine.name} reports no credit left on the key"
    st, d = engine.call("GET", "/models")
    ids = [m.get("id") for m in ((d or {}).get("data") or [])] if st == 200 else None
    if ids is None:
        return f"{engine.name} did not answer its model list"
    if engine.model not in ids:
        return f"{engine.name} does not list {engine.model} for this key"
    return None


def _openrouter_error(status: int, body) -> str:
    """D-12: a message a person can act on (e.g. openrouter 402: insufficient credits)."""
    err = (body or {}).get("error") if isinstance(body, dict) else None
    message = err.get("message") if isinstance(err, dict) else err
    return f"openrouter {status}: {message or 'no message from OpenRouter'}"


# D-37: one engine for hosted providers, everything that differs in the profile. D-39: the base
# URL lives here, never in a setting -- the tests' override comes from the environment only.
PROVIDERS = {
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "auth": lambda key: {"Authorization": f"Bearer {key}"},
        "headers": {"HTTP-Referer": "https://github.com/JotunheimPress/ai_ecosystem",
                    "X-Title": "AI Ecosystem"},
        "privacy": {"provider": {"data_collection": "deny"}},          # D-7
        "params": _openrouter_params,
        "health": _openrouter_health,
        "error": _openrouter_error,
    },
}


def hosted_engine(route: str, settings: dict, environ=os.environ) -> "HostedEngine":
    profile = PROVIDERS.get(route)
    if profile is None:
        names = ", ".join(sorted(PROVIDERS))
        raise ValueError(f"ORACLE_ROUTE must be local, halo or one of {names}, not {route!r}")
    url = environ.get(f"ORACLE_{route.upper()}_URL") or profile["base_url"]    # D-39: env only
    return HostedEngine(route, profile, url, settings)


def close_upstream(conn: http.client.HTTPConnection, resp=None) -> None:
    """The reply is done: release the response's reader, then close. Idempotent."""
    if resp is not None:
        try:
            resp.close()           # drops the reader's claim on the socket
        except Exception:
            pass
    try:
        conn.close()
    except OSError:
        pass


def reset_upstream(conn: http.client.HTTPConnection, resp=None) -> None:
    """Kill an upstream connection now: shut the socket down (which unblocks a read parked in
    the response's reader), release the reader, and close with SO_LINGER 0 so the wire gets an
    RST -- that is what tells the provider to stop, and it stops the billing (D-11)."""
    sock = conn.sock
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    if resp is not None:
        try:
            resp.close()
        except Exception:
            pass
    if sock is not None:
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        except OSError:
            pass
    try:
        conn.close()
    except OSError:
        pass


def _chunk_text(chunk: dict, chat: bool) -> Optional[str]:
    choices = chunk.get("choices") or []
    if not choices:
        return None
    if chat:
        return (choices[0].get("delta") or {}).get("content")
    return choices[0].get("text")


class HostedEngine:
    """One engine for OpenAI-shaped hosted providers, with a profile for each (D-37). Oracle's
    KoboldCPP-shaped requests are translated per D-11 (grammar refused with 422, samplers the
    model's endpoints do not list dropped and reported), replies and streams are translated back
    into KoboldCPP's shapes, errors surface as 502 with the provider's message (D-12), and health
    asks about the key (D-36). The key is never logged and is in no error text."""

    features = {"grammar": False, "json_schema": False, "seed": True, "dry": False,
                "xtc": False, "prompt_cache": False, "raw_completions": True,
                "tokencount": "estimate"}
    leaves_machine = True

    def __init__(self, name: str, profile: dict, url: str, settings: dict):
        u = urllib.parse.urlsplit(url)
        self.name, self.profile = name, profile
        self.route = name                       # D-38: where is the provider's name
        self.url = url.rstrip("/")
        self.host, self.port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        # The base URL may carry a path (openrouter: /api/v1); every request path is relative
        # to it, so it is prefixed here once (the fake's base has none, as most self-hosted
        # OpenAI-shaped servers' don't).
        self.base_path = (u.path or "").rstrip("/")
        self.model = settings.get(f"ORACLE_{name.upper()}_MODEL") or None
        self.fallback = settings.get(f"ORACLE_{name.upper()}_FALLBACK") or None
        self.deny = settings.get(f"ORACLE_{name.upper()}_DATA", "deny") == "deny"
        mx = settings.get("ORACLE_MAX_CONTEXT")
        self.max_context = int(mx) if mx else None   # None: the model's own context wins
        self.key_dir = settings.get("ORACLE_KEY_DIR", "/run/secrets")
        self.connect_timeout = HOSTED_CONNECT_TIMEOUT
        self.first_byte_timeout = HOSTED_FIRST_BYTE_TIMEOUT
        self.stream_idle_timeout = HOSTED_STREAM_IDLE_TIMEOUT
        self._lock = threading.Lock()
        self._health = (0.0, False, "not checked yet")
        self._endpoint_info = (0.0, None, False)   # (when, (context, supported) | None, readable?)
        self._streams = {}                         # genkey -> the upstream connection to close
        self._dropped_logged = set()
        self._endpoints()      # D-35: read the endpoints when the engine loads; retried on demand

    def key(self) -> Optional[str]:
        try:
            with open(os.path.join(self.key_dir, f"{self.name}-key"), encoding="utf-8") as f:
                return f.read().strip() or None
        except OSError:
            return None

    def headers(self) -> dict:
        h = dict(self.profile["auth"](self.key() or ""))
        h.update(self.profile.get("headers") or {})
        return h

    def connect(self, timeout: float) -> http.client.HTTPConnection:
        cls = http.client.HTTPSConnection if urllib.parse.urlsplit(self.url).scheme == "https" \
            else http.client.HTTPConnection
        conn = cls(self.host, self.port, timeout=self.connect_timeout)
        try:
            conn.connect()
        except OSError as exc:
            conn.close()
            raise EngineDown(f"{self.name} at {self.url} is not answering ({type(exc).__name__})") from None
        conn.sock.settimeout(timeout)
        return conn

    def call(self, method: str, path: str, payload: Optional[dict] = None, timeout: float = 30.0):
        """A small JSON request to the provider: (status, decoded body or None)."""
        conn = self.connect(timeout)
        try:
            body = None if payload is None else json.dumps(payload).encode()
            headers = self.headers()
            headers["Host"] = f"{self.host}:{self.port}"
            if body:
                headers["Content-Type"] = "application/json"
            conn.request(method, self.base_path + path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except ValueError:
                return resp.status, None
        except OSError as exc:
            raise EngineDown(f"{self.name} did not answer ({type(exc).__name__})") from None
        finally:
            conn.close()

    def _endpoints(self):
        """(context, supported_parameters) from the profile's listing, or None (D-35: then the
        fields pass as D-11 says). Read when the engine loads, a failed read retried once a min."""
        params = self.profile.get("params")
        if params is None:                     # a profile with no listing to read
            return None
        with self._lock:
            when, value, ok = self._endpoint_info
            if ok or (when and time.monotonic() - when < 60.0):
                return value
        try:
            value = params(self)
        except EngineDown:
            value = None
        with self._lock:
            self._endpoint_info = (time.monotonic(), value, value is not None)
        return value

    def health(self):
        """(up, reason), the answer at most HEALTH_TTL old (D-36); requests update it as well."""
        with self._lock:
            when, up, reason = self._health
        if time.monotonic() - when < HEALTH_TTL:
            return up, reason
        if self.key() is None:
            return self._set_health(False, f"no key file at {self.key_dir}/{self.name}-key")
        if not self.model:
            return self._set_health(False, f"no model configured for {self.name}")
        try:
            reason = self.profile["health"](self)
        except EngineDown as exc:
            reason = str(exc)
        return self._set_health(reason is None, reason)

    def _set_health(self, up: bool, reason: Optional[str]):
        with self._lock:
            self._health = (time.monotonic(), up, reason)
        return up, reason

    def capabilities(self) -> dict:
        info = self._endpoints()
        if info and isinstance(info[0], int):
            context = min(info[0], self.max_context) if self.max_context else info[0]
        else:
            context = self.max_context          # unknown listing: the ceiling, or None
        up, reason = self.health()
        return {"engine": self.name, "where": self.route, "model": self.model, "context": context,
                "leaves_machine": True, "engine_up": up, "reason": reason,
                "features": dict(self.features)}

    def tokencount(self, text: str) -> dict:
        tokens = -(-len(text) * 2 // 7)        # ceil(chars / 3.5): errs high, so budgets stay safe
        return {"tokens": tokens, "exact": False}

    def _track(self, genkey: str, conn, resp=None) -> None:
        with self._lock:
            self._streams[genkey] = (conn, resp)

    def abort(self, genkey: str) -> dict:
        """Reset that request's upstream connection: the relay's read fails at once and the
        provider sees an RST, which also stops the billing (D-11)."""
        with self._lock:
            entry = self._streams.pop(genkey, None)
        if entry is not None:
            reset_upstream(*entry)
        return {"success": entry is not None}

    def map_request(self, path: str, body: dict):
        """KoboldCPP's request (or Oracle's own /v1/*) -> the provider's (D-11, D-34, D-7, D-35).
        Returns (upstream path, upstream body, dropped names, (status, payload) error or None)."""
        upstream, field = TRANSLATED[path]
        if body.get("grammar"):
            return upstream, {}, [], (422, {"error": f"grammar is not available on the {self.name} route"})
        fmt = body.get("response_format")
        if isinstance(fmt, dict) and ("json_schema" in fmt or fmt.get("type") == "json_schema"):
            return upstream, {}, [], (422, {"error": f"response_format with a schema is not available on the {self.name} route"})
        supported = (self._endpoints() or (None, None))[1]
        out = {field: body.get(field, "" if field == "prompt" else [])}
        if self.model:
            if self.fallback:
                out["models"] = [self.model, self.fallback]          # D-34: the fallback second
            else:
                out["model"] = self.model
        if self.deny:
            out.update(self.profile["privacy"])                       # D-7
        dropped = []
        for name, value in body.items():
            name = RENAME.get(name, name)
            if name in ("prompt", "messages", "model", "models", "provider", "grammar",
                        "response_format", "genkey"):
                continue                    # handled above, or Oracle's own bookkeeping
            if name not in PASSED:
                dropped.append(name)
            elif supported is not None and name in GATED and name not in supported:
                dropped.append(name)                                  # D-35: dropped and reported
            else:
                out[name] = value
        if path == "/api/extra/generate/stream":
            out["stream"] = True
        for name in dropped:
            if name not in self._dropped_logged:
                self._dropped_logged.add(name)
                log(f"dropped {name!r}: the {self.name} route does not pass it")
        return upstream, out, dropped, None


# ---- HTTP -----------------------------------------------------------------------------------

class Oracle:
    """The settings and the current engine; `reload` swaps both at once."""

    def __init__(self, environ=os.environ):
        self.environ = environ
        self.lock = threading.Lock()
        self.reload()

    def reload(self) -> dict:
        s = load_settings(self.environ)
        route = s["ORACLE_ROUTE"]
        if route in ("local", "halo"):
            engine = KoboldEngine(s["ORACLE_KOBOLD_URL"], route)
        else:
            engine = hosted_engine(route, s, self.environ)      # D-37: one engine, a profile each
        with self.lock:
            self.settings, self.engine = s, engine
        log(f"engine {engine.name} at {engine.url} (route {engine.route})")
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
                    payload = {"engine": engine.name, "route": engine.route,
                               "engine_up": cap["engine_up"], "version": VERSION}
                    if cap.get("reason") is not None:
                        payload["reason"] = cap["reason"]
                    return self._json(200, payload)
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
                if isinstance(engine, HostedEngine):
                    return self._forward_hosted(engine)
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

        def _forward_hosted(self, engine: HostedEngine) -> None:
            """The hosted route: translated per D-11, or a 501 naming what is not served."""
            path = self.path.split("?")[0]
            if self.command == "POST" and path in TRANSLATED:
                return self._generate(engine, path)
            if self.command == "GET":
                if path == "/api/v1/model":
                    return self._json(200, {"result": f"{engine.name}/{engine.model or 'inactive'}"})
                if path == "/api/extra/version":
                    return self._json(200, {"result": "Oracle", "version": VERSION,
                                            "engine": engine.name})
                if path == "/api/extra/true_max_context_length":
                    info = engine._endpoints()
                    if info and isinstance(info[0], int):
                        value = min(info[0], engine.max_context) if engine.max_context else info[0]
                    else:
                        value = engine.max_context
                    return self._json(200, {"value": value})
            if self.command == "POST" and path == "/api/extra/tokencount":
                text = self._json_body().get("prompt")
                if not isinstance(text, str):
                    return self._json(400, {"error": "prompt must be a string"})
                return self._json(200, {"value": -(-len(text) * 2 // 7)})
            if self.command == "POST" and path == "/api/extra/abort":
                genkey = self._json_body().get("genkey")
                if not isinstance(genkey, str) or not genkey:
                    return self._json(400, {"error": "genkey must be a non-empty string"})
                return self._json(200, engine.abort(genkey))
            return self._json(501, {"error": f"the {engine.name} route does not serve {self.command} {path}"})

        def _generate(self, engine: HostedEngine, path: str) -> None:
            body = self._json_body()
            upstream_path, upstream, dropped, error = engine.map_request(path, body)
            if error:
                return self._json(*error)
            genkey = body.get("genkey")
            translate = path == "/api/extra/generate/stream"    # /v1/* streams pass through as they are
            resp = None
            try:
                conn = engine.connect(engine.first_byte_timeout)
            except EngineDown as exc:
                return self._json(502, {"error": str(exc)})
            try:
                payload = json.dumps(upstream).encode()
                headers = engine.headers()
                headers["Host"] = f"{engine.host}:{engine.port}"
                headers["Content-Type"] = "application/json"
                conn.request("POST", engine.base_path + upstream_path, body=payload, headers=headers)
                if isinstance(genkey, str) and genkey:
                    engine._track(genkey, conn)
                try:
                    resp = conn.getresponse()      # the first byte is D-12's 120 s
                except OSError as exc:
                    raise EngineDown(f"{engine.name} did not answer ({type(exc).__name__})") from None
                if isinstance(genkey, str) and genkey:
                    engine._track(genkey, conn, resp)
                if resp.status != 200:
                    try:
                        err_body = json.loads(resp.read() or b"null")
                    except ValueError:
                        err_body = None
                    reason = engine.profile["error"](resp.status, err_body)
                    if resp.status in (401, 402, 403) or (resp.status == 404 and "guardrail" in reason):
                        engine._set_health(False, reason)   # D-36: a refusal marks the engine down
                    return self._json(502, {"error": reason})
                engine._set_health(True, None)
                if conn.sock:
                    conn.sock.settimeout(engine.stream_idle_timeout)
                if translate or body.get("stream"):
                    return self._relay_stream(engine, conn, resp, dropped, genkey, translate)
                try:
                    data = json.loads(resp.read() or b"null")
                except ValueError:
                    raise EngineDown(f"{engine.name} sent a reply that is not JSON") from None
                except OSError as exc:
                    raise EngineDown(f"{engine.name} did not answer ({type(exc).__name__})") from None
                extra = {"X-Oracle-Dropped": ", ".join(dropped)} if dropped else None
                if upstream_path == "/chat/completions":
                    return self._json(200, data, extra)
                choice = (data.get("choices") or [{}])[0] if isinstance(data, dict) else {}
                usage = (data.get("usage") or {}) if isinstance(data, dict) else {}
                return self._json(200, {"results": [{"text": choice.get("text", ""),
                                                     "finish_reason": choice.get("finish_reason"),
                                                     "completion_tokens": usage.get("completion_tokens")}]},
                                  extra)
            except EngineDown as exc:
                return self._json(502, {"error": str(exc)})     # D-12: a timeout is a 502 too
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            finally:
                if isinstance(genkey, str) and genkey:
                    with engine._lock:
                        engine._streams.pop(genkey, None)
                close_upstream(conn, resp)

        def _relay_stream(self, engine: HostedEngine, conn, resp, dropped, genkey,
                          translate: bool) -> None:
            """The provider's SSE back to the caller, a token at a time: translated into
            `data: {"token": ...}` events, or passed through unchanged for Oracle's own /v1/*."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            if dropped:
                self.send_header("X-Oracle-Dropped", ", ".join(dropped))
            self.end_headers()
            closed = False
            try:
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    data = line
                    if translate:
                        if not line.startswith(b"data: "):
                            continue           # comments, event names, the blank separators
                        payload = line[6:].strip()
                        if payload == b"[DONE]":
                            break
                        try:
                            text = _chunk_text(json.loads(payload), False)
                        except ValueError:
                            continue
                        data = b"data: " + json.dumps({"token": text}).encode() + b"\n\n" if text else None
                    if data:
                        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
                        self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                close_upstream(conn, resp)
                closed = True
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True   # the caller left: stop the generation, not just the relay
            except OSError:
                self.close_connection = True   # the provider went away or the stream idled out
            finally:
                if genkey:
                    with engine._lock:
                        engine._streams.pop(genkey, None)
                if not closed:
                    reset_upstream(conn, resp)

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
