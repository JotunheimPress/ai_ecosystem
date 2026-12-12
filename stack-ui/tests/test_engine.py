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
    assert "engine = stackctl.engine()" in api
    assert '{**_err(exc), "engine": engine}' in api   # shown when `stack status` fails too
    assert 'self._show_engine(ov["engine"])' in ui


def test_a_socket_it_may_not_use_is_not_called_refused(monkeypatch, sock_dir):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    inner = sock_dir / "locked"
    inner.mkdir()
    path = inner / "podman.sock"
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(path))
    s.listen(1)
    inner.chmod(0)
    try:
        monkeypatch.setenv("CONTAINER_HOST", f"unix://{path}")
        e = stackctl.engine()
        assert e["ok"] is False and e["problem"] == "unusable" and "ermission" in e["error"]
    finally:
        inner.chmod(0o700)
        s.close()


def test_overview_carries_the_engine_when_status_fails(monkeypatch):
    from services import stack_api

    def boom():
        raise stackctl.StackError("timed out")
    monkeypatch.setattr(stackctl, "status", boom)
    monkeypatch.setattr(stackctl, "engine", lambda: {"ok": False, "problem": "refused"})
    ov = stack_api.StackApi().overview()
    assert ov["ok"] is False and ov["engine"] == {"ok": False, "problem": "refused"}
