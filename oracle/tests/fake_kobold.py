"""A fake KoboldCPP for Oracle's tests: just enough of its API, and a record of what it was sent.

Streams send one SSE event per token, TOKEN_GAP apart, and note when their caller went away.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKENS = ["Once", " upon", " a", " time", ",", " a", " lizard", " ruled", "."]
TOKEN_GAP = 0.1
PAGE = b"<!doctype html><title>KoboldAI Lite</title>\n" + bytes(range(256))   # any bytes at all


class FakeKobold:
    def __init__(self, model: str = "koboldcpp/test-model-q4", context: int = 8192):
        self.model, self.context = model, context
        self.requests = []                 # (method, path, decoded JSON body or raw bytes)
        self.aborted = set()               # genkeys asked to stop
        self.stream_closed = threading.Event()   # a stream's caller disconnected
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, status, payload, ctype="application/json"):
                body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    return json.loads(raw) if raw else {}
                except ValueError:
                    return raw

            def do_GET(self):
                fake.requests.append(("GET", self.path, None))
                if self.path == "/api/v1/model":
                    return self._send(200, {"result": fake.model})
                if self.path == "/api/extra/true_max_context_length":
                    return self._send(200, {"value": fake.context})
                if self.path == "/":
                    return self._send(200, PAGE, "text/html")
                return self._send(404, {"detail": "not found"})

            def do_POST(self):
                body = self._read()
                fake.requests.append(("POST", self.path, body))
                if self.path == "/api/extra/tokencount":
                    return self._send(200, {"value": len(body.get("prompt", "").split())})
                if self.path == "/api/extra/abort":
                    fake.aborted.add(body.get("genkey"))
                    return self._send(200, {"success": True})
                if self.path == "/api/v1/generate":
                    return self._send(200, {"results": [{"text": "".join(TOKENS), "finish_reason": "stop"}]})
                if self.path in ("/v1/completions", "/v1/chat/completions"):
                    return self._send(200, {"echo": body})          # tests read what arrived
                if self.path == "/api/extra/generate/stream":
                    return self._stream(body.get("genkey"))
                return self._send(404, {"detail": "not found"})

            def _stream(self, genkey):
                # Close-delimited, like KoboldCPP's own SSE replies: no length, no chunking.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    for tok in TOKENS:
                        if genkey in fake.aborted:
                            break
                        self.wfile.write(b"event: message\ndata: " + json.dumps({"token": tok}).encode() + b"\n\n")
                        self.wfile.flush()
                        time.sleep(TOKEN_GAP)
                except (BrokenPipeError, ConnectionResetError):
                    fake.stream_closed.set()

        return H
