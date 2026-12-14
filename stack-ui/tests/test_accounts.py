"""The Accounts screen's server side: `stackctl.set_password` and `StackApi.set_password`, against a fake
`stack` that records its argv and stdin. Local network only, the rules checked before anything runs, the
password only ever on stdin and never in the answer.

    .venv/bin/python -m pytest -q tests/test_accounts.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

from services import stackctl  # noqa: E402
from services.stack_api import StackApi  # noqa: E402

PW = "a long enough password"

FAKE_STACK = r"""#!/usr/bin/env bash
printf '%s\n' "$*" > "$FAKE_STATE/args"
cat > "$FAKE_STATE/stdin"
case "$(cat "$FAKE_STATE/mode")" in
  ok)      echo "password of $2 reset; they are told at their next sign-in" ;;
  noone)   echo "jp-auth: no account with that name" >&2; exit 1 ;;
  hang)    sleep 30 & wait ;;
  down)    echo "jp-auth isn't running (container jp-auth): start it from bifrost first"; exit 1 ;;
esac
"""


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    (state / "mode").write_text("ok")
    stack = tmp_path / "stack"
    stack.write_text(FAKE_STACK)
    stack.chmod(0o755)
    monkeypatch.setattr(stackctl, "STACK", stack)
    monkeypatch.setenv("FAKE_STATE", str(state))
    monkeypatch.setattr(stackctl, "_env", lambda: {"PATH": "/usr/bin:/bin", "FAKE_STATE": str(state)})
    tok = stackctl.REQUEST_LAN.set(True)
    yield state
    stackctl.REQUEST_LAN.reset(tok)


def test_the_password_goes_on_stdin_and_never_comes_back(fake):
    r = StackApi().set_password("admin", PW)
    assert r == {"ok": True, "message": "password of admin reset; they are told at their next sign-in"}
    assert (fake / "args").read_text().strip() == "password admin"
    assert (fake / "stdin").read_text() == PW + "\n"
    assert PW not in str(r)


def test_only_from_the_local_network(fake):
    tok = stackctl.REQUEST_LAN.set(False)
    try:
        r = StackApi().set_password("admin", PW)
        assert not r["ok"] and "local network" in r["error"]
        assert StackApi().accounts() == {"ok": True, "lan": False}
    finally:
        stackctl.REQUEST_LAN.reset(tok)
    assert not (fake / "args").exists()
    assert StackApi().accounts() == {"ok": True, "lan": True}


@pytest.mark.parametrize("name, password, says", [
    ("", PW, "account name"),
    ("-rf", PW, "account name"),
    ("x" * 65, PW, "account name"),
    ("ad\x07min", PW, "account name"),
    ("admin", "short", "10–256"),
    ("admin", "x" * 257, "10–256"),
    ("admin", "two\nlines here", "one line"),
])
def test_bad_input_is_refused_before_anything_runs(fake, name, password, says):
    r = StackApi().set_password(name, password)
    assert not r["ok"] and says in r["error"]
    assert not (fake / "args").exists()


@pytest.mark.parametrize("mode, says", [("noone", "no account with that name"), ("down", "jp-auth isn't running")])
def test_what_jp_auth_says_is_passed_on(fake, mode, says):
    (fake / "mode").write_text(mode)
    r = StackApi().set_password("someone", PW)
    assert not r["ok"] and r["error"].startswith(says.split()[0]) and says in r["error"]
    assert PW not in r["error"]


def test_a_stuck_jp_auth_times_out_whole(fake, monkeypatch):
    import time
    monkeypatch.setattr(stackctl, "PASSWORD_TIMEOUT", 1)
    (fake / "mode").write_text("hang")                 # a child that holds the pipes, as podman exec does
    start = time.monotonic()
    r = StackApi().set_password("admin", PW)
    assert time.monotonic() - start < 10
    assert not r["ok"] and "didn't answer in time" in r["error"]


def test_no_stack_and_odd_text_are_plain_errors(fake, monkeypatch):
    r = StackApi().set_password("admin", "bad \ud800 surrogate here")
    assert not r["ok"] and "ordinary text" in r["error"]
    monkeypatch.setattr(stackctl, "STACK", fake / "missing")
    r = StackApi().set_password("admin", PW)
    assert not r["ok"] and "stack not found" in r["error"]


def test_the_screen_is_in_the_sidebar_and_routed():
    page = (Path(__file__).resolve().parents[1] / "appcode" / "stackui.py").read_text()
    assert '"accounts": AccountsView' in page and 'SidebarItem(id="accounts"' in page
