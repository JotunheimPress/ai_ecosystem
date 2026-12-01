"""Release VRAM (ComfyUI's /free) reports what happened, against a fake ComfyUI.

    .venv/bin/python -m pytest -q tests/test_release_vram.py
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

from services import vram  # noqa: E402

GB = 1024 ** 3


@pytest.fixture()
def comfy(monkeypatch):
    """Holds `held` bytes; /free drops it to `after` only when no job runs, as ComfyUI does.
    `starts` jobs begin once /free has been sent; `broken` GETs answer 500."""
    state = {"held": 13 * GB, "after": 0, "running": 0, "pending": 0, "starts": 0,
             "broken": False, "freed": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _send(self, data):
            body = json.dumps(data).encode()
            self.send_response(500 if state["broken"] and self.command == "GET" else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/queue":
                self._send({"queue_running": [[]] * state["running"],
                            "queue_pending": [[]] * state["pending"]})
            else:
                self._send({"devices": [{"type": "cuda", "torch_vram_total": state["held"]}]})

        def do_POST(self):
            assert self.path == "/free"
            self.rfile.read(int(self.headers["Content-Length"]))
            state["freed"] += 1
            if not state["running"]:
                state["held"] = state["after"]
            state["running"] += state["starts"]
            self._send({})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(vram, "COMFY", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setattr(vram, "RELEASE_WAIT", 0.3)
    monkeypatch.setattr(vram, "RELEASE_POLL", 0.01)
    monkeypatch.setattr(vram, "stats", lambda: {})
    yield state
    srv.shutdown()
    srv.server_close()


def release():
    return vram.free_vram()[1]


def test_idle_reports_what_was_freed(comfy):
    r = release()
    assert (r["state"], r["kind"]) == ("freed", "success")
    assert r["message"] == "ComfyUI released 13.0 GB."


def test_partial_release_says_what_is_left(comfy):
    comfy["after"] = 3 * GB
    assert release()["message"] == "ComfyUI released 10.0 GB and still holds 3.0 GB."


def test_busy_is_queued_not_success_and_still_sent(comfy):
    comfy["running"] = 1
    r = release()
    assert (r["state"], r["kind"], comfy["freed"]) == ("queued", "info", 1)
    assert "queued until the current job finishes" in r["message"]
    assert "load models again" not in r["message"]


def test_waiting_jobs_are_named(comfy):
    comfy["running"], comfy["pending"] = 1, 2
    assert "The next 2 jobs in its queue will load models again" in release()["message"]


def test_nothing_held(comfy):
    comfy["held"] = 0
    assert release()["state"] == "empty"


def test_memory_that_does_not_fall_is_not_success(comfy):
    comfy["after"] = 13 * GB
    r = release()
    assert (r["state"], r["kind"]) == ("unchanged", "info")
    assert "still holds 13.0 GB" in r["message"]


def test_job_that_starts_before_memory_falls(comfy):
    comfy["after"], comfy["starts"] = 13 * GB, 1
    assert release()["state"] == "queued"


def test_job_that_starts_after_memory_falls_does_not_hide_the_release(comfy):
    comfy["starts"] = 1
    assert release()["state"] == "freed"


def test_unreadable_figures_claim_nothing(comfy):
    comfy["broken"] = True
    assert release()["state"] == "unknown"


def test_unreachable(monkeypatch):
    monkeypatch.setattr(vram, "COMFY", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError, match="could not reach ComfyUI"):
        vram.free_vram()
