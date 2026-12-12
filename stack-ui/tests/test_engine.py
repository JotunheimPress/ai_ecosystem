"""The podman-socket check behind the dashboard's "can't reach podman" strip (stackctl.engine)."""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))
from services import stackctl  # noqa: E402


@pytest.fixture()
def sock_dir():
    # AF_UNIX paths are limited to ~108 bytes; pytest's tmp_path can be longer.
    import tempfile
    with tempfile.TemporaryDirectory(prefix="eng") as d:
        yield Path(d)


def test_the_dev_server_is_not_checked(monkeypatch):
    monkeypatch.delenv("CONTAINER_HOST", raising=False)
    assert stackctl.engine() == {"ok": True, "checked": False}


def test_a_missing_socket_is_reported(monkeypatch, sock_dir):
    monkeypatch.setenv("CONTAINER_HOST", f"unix://{sock_dir}/podman.sock")
    e = stackctl.engine()
    assert e["ok"] is False and e["problem"] == "missing" and e["socket"] == f"{sock_dir}/podman.sock"


def test_a_socket_nobody_listens_on_is_reported(monkeypatch, sock_dir):
    path = sock_dir / "podman.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    s.close()                       # the file stays, nothing listens: a dead socket
    monkeypatch.setenv("CONTAINER_HOST", f"unix://{path}")
    e = stackctl.engine()
    assert e["ok"] is False and e["problem"] == "refused"


def test_a_listening_socket_is_fine(monkeypatch, sock_dir):
    path = sock_dir / "podman.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    s.listen(1)
    try:
        monkeypatch.setenv("CONTAINER_HOST", f"unix://{path}")
        assert stackctl.engine() == {"ok": True, "checked": True}
    finally:
        s.close()


def test_the_page_shows_it_on_every_screen():
    ui = (Path(__file__).resolve().parents[1] / "appcode" / "stackui.py").read_text()
    assert 'CellConfig(id="engine", height="auto", hidden=True)' in ui
    assert 'self._show_engine(ov.get("engine"))' in ui
    assert "systemctl --user restart podman.socket" in ui
    api = (Path(__file__).resolve().parents[1] / "appcode" / "services" / "stack_api.py").read_text()
    assert '"engine": stackctl.engine()' in api
