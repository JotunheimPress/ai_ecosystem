"""My App: the smallest Pantheon AI Ecosystem frontend. Replace this with your app; keep the contract.

The contract (docs/wiki/frontend-template.md in ai_ecosystem):
- GET /api/health answers 200 once the app serves; the stack's health probe and the dashboard
  read it (frontend.json "health").
- Text goes through Oracle (oracle.py). Say when the text leaves this machine.
- Anything kept between runs goes in /app/data, which run-podman.sh mounts from the repo's data/.
"""
from __future__ import annotations

import json
import signal
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import oracle

PAGE = """<!doctype html><meta charset="utf-8"><title>My App</title>
<style>body{font:16px system-ui;max-width:40rem;margin:2rem auto}#out{white-space:pre-wrap}
.warn{color:#a40}</style>
<h1>My App</h1><p id="engine">…</p>
<form id="f"><input id="q" size="50" placeholder="Ask something"><button>Ask</button></form>
<p id="out"></p>
<script>
fetch("/api/text").then(r => r.json()).then(t => {
  const e = document.getElementById("engine");
  if (!t.up) { e.textContent = "Text is not available right now."; return; }
  e.textContent = `Text: ${t.model} (${t.engine}, ${t.where})`;
  if (t.leaves_machine) { e.textContent += " · what you type is sent off this machine"; e.className = "warn"; }
});
document.getElementById("f").onsubmit = async ev => {
  ev.preventDefault();
  const out = document.getElementById("out"); out.textContent = "";
  const r = await fetch("/api/ask", {method: "POST", headers: {"Content-Type": "application/json"},
                                     body: JSON.stringify({question: document.getElementById("q").value})});
  const rd = r.body.getReader(), dec = new TextDecoder();
  for (;;) { const {done, value} = await rd.read(); if (done) break; out.textContent += dec.decode(value); }
};
</script>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):  # noqa: N802
        if self.path == "/api/health":
            self._json(200, {"ok": True})
        elif self.path == "/api/text":
            try:
                c = oracle.capabilities()
                self._json(200, {"up": c["engine_up"], **{k: c[k] for k in
                                 ("engine", "where", "model", "context", "leaves_machine")}})
            except oracle.OracleError:
                self._json(200, {"up": False})
        elif self.path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if self.path != "/api/ask":
            return self._json(404, {"error": "not found"})
        try:
            q = str(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))["question"])[:2000]
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"error": "send {\"question\": \"…\"}"})
        # A genkey per request, so a reader who leaves stops the generation (oracle.stream).
        body = {"messages": [{"role": "user", "content": q}], "max_tokens": 300,
                "temperature": 0.7, "genkey": f"my-app-{uuid.uuid4().hex[:12]}"}
        try:
            features = oracle.capabilities().get("features", {})
        except oracle.OracleError as e:
            return self._json(503, {"error": str(e)})
        if features.get("dry"):
            body["dry_multiplier"] = 0.8          # optional: only where the engine has DRY
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        pieces = oracle.stream("/v1/chat/completions", body)
        try:
            for piece in pieces:
                data = piece.encode()
                if data:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                    self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            oracle.abort(body["genkey"])          # the reader left: free the model
        except oracle.OracleError as e:
            msg = f"\n[text failed: {e}]".encode()
            self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(msg), msg))
        finally:
            pieces.close()


if __name__ == "__main__":
    # As a container's first process Python has no default SIGTERM handler, so `podman stop`
    # would wait 10 s and kill it. Exit cleanly instead.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print("my-app on :7890")
    ThreadingHTTPServer(("0.0.0.0", 7890), Handler).serve_forever()
