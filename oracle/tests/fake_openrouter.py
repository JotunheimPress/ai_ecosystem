"""A fake OpenRouter for Oracle's tests: the wire shapes the live probe captured (tools/orctl,
captures on dev_openrouter), plus knobs for the failure cases. Configurable enough to double as
the made-up second provider profile in the tests (another auth header, privacy field, health check).

Streams send one OpenAI chunk per token, TOKEN_GAP apart, and note when their caller went away.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKENS = ["Once", " upon", " a", " time", ",", " a", " lizard", " ruled", "."]
TOKEN_GAP = 0.1

GUARDRAIL_404 = {"error": {"message": "0 endpoints out of 2 requested are available matching "
                                    "your guardrail restrictions and data policy. We removed "
                                    "them for the following reasons..."}}


def low(headers) -> dict:
    """Header names, lower-cased, so tests can look them up without guessing the case."""
    return {k.lower(): v for k, v in headers.items()}


class FakeOpenrouter:
    def __init__(self, *, key: str = "sk-or-v1-test", base_path: str = "", auth_header: str = "Authorization",
                 auth_prefix: str = "Bearer ", model: str = "thedrummer/cydonia-24b-v4.1",
                 other_model: str = "openai/gpt-5.4", context: int = 131072,
                 supported: list | None = None, limit_remaining: int | None = None,
                 models_answer: bool = True, health_path: str | None = None,
                 health_needs_auth: bool = False):
        self.key, self.auth_header, self.auth_prefix = key, auth_header, auth_prefix
        self.base_path = base_path.rstrip("/")   # a base URL may carry a path, like /api/v1
        self.model, self.other_model, self.context = model, other_model, context
        self.supported = supported              # None: /endpoints answers 404 (list unreadable)
        self.limit_remaining = limit_remaining  # None: no limit set; 0: used up
        self.models_answer = models_answer      # False: the model is missing from /models
        self.health_path, self.health_needs_auth = health_path, health_needs_auth
        self.requests = []                      # (method, path, headers, decoded body or None)
        self.stream_closed = threading.Event()  # a stream's caller (Oracle) went away
        self.next_status = None                 # one-shot: the next completion returns this...
        self.next_body = None                   # ...with this JSON body (e.g. the guardrail 404)
        self.hang = False                       # completions never answer (for the timeout tests)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _authed(self, headers) -> bool:
        return headers.get(self.auth_header.lower()) == self.auth_prefix + self.key

# ---- handler ---------------------------------------------------------------------------------

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, status, payload):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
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

            def _path(self):
                if fake.base_path and self.path.startswith(fake.base_path):
                    return self.path[len(fake.base_path):] or "/"
                return self.path

            def do_GET(self):
                fake.requests.append((self.command, self.path, low(self.headers), None))
                self.path = self._path()
                if self.path == "/models":
                    ids = [fake.model] if fake.models_answer else []
                    if fake.other_model:
                        ids.append(fake.other_model)
                    return self._send(200, {"data": [{"id": i} for i in ids]})
                if self.path.startswith("/models/") and self.path.endswith("/endpoints"):
                    if fake.supported is None:
                        return self._send(404, {"error": {"message": "no such model"}})
                    return self._send(200, {"data": {"endpoints": [
                        {"context_length": fake.context, "supported_parameters": fake.supported}]}})
                if self.path == "/key":
                    if not fake._authed(self.headers):
                        return self._send(401, {"error": {"message": "No auth credentials found"}})
                    return self._send(200, {"data": {"limit_remaining": fake.limit_remaining}})
                if fake.health_path and self.path == fake.health_path:
                    if fake.health_needs_auth and not fake._authed(self.headers):
                        return self._send(401, {"error": {"message": "No auth credentials found"}})
                    return self._send(200, {"ok": True})
                return self._send(404, {"error": {"message": "not found"}})

            def do_POST(self):
                self.path = self._path()
                body = self._read()
                fake.requests.append((self.command, self.path, low(self.headers), body))
                if self.path not in ("/completions", "/chat/completions"):
                    return self._send(404, {"error": {"message": "not found"}})
                if fake.hang:
                    time.sleep(5)                # the client gives up long before this
                if not fake._authed(self.headers):
                    return self._send(401, {"error": {"message": "No auth credentials found"}})
                if fake.next_status is not None:
                    status, payload = fake.next_status, fake.next_body
                    fake.next_status = fake.next_body = None
                    return self._send(status, payload)
                if body.get("stream"):
                    return self._stream(self.path == "/chat/completions")
                text = "".join(TOKENS)
                usage = {"prompt_tokens": 3, "completion_tokens": len(TOKENS),
                         "total_tokens": 3 + len(TOKENS)}
                if self.path == "/chat/completions":
                    return self._send(200, {"id": "chatcmpl-test", "model": fake.model, "usage": usage,
                                            "choices": [{"index": 0, "finish_reason": "stop",
                                                         "message": {"role": "assistant",
                                                                     "content": text}}]})
                return self._send(200, {"id": "cmpl-test", "model": fake.model, "usage": usage,
                                        "choices": [{"index": 0, "finish_reason": "stop",
                                                     "text": text}]})

            def _stream(self, chat: bool):
                # Close-delimited SSE, like the real thing: no length, no chunking.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

                def chunk(tok):
                    if chat:
                        choice = {"index": 0, "delta": {"content": tok}, "finish_reason": None}
                    else:
                        choice = {"index": 0, "text": tok, "finish_reason": None}
                    return json.dumps({"id": "cmpl-test", "choices": [choice]}).encode()

                try:
                    for tok in TOKENS:
                        self.wfile.write(b"data: " + chunk(tok) + b"\n\n")
                        self.wfile.flush()
                        time.sleep(TOKEN_GAP)
                    last = {"index": 0, "finish_reason": "stop"}
                    if chat:
                        last["delta"] = {}
                    else:
                        last["text"] = ""
                    self.wfile.write(b"data: " + json.dumps({"id": "cmpl-test",
                                                             "choices": [last]}).encode() + b"\n\n")
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    fake.stream_closed.set()

        return H

