"""`stack password` against a fake podman that plays the jp-auth container: it records how it was called
and what came on stdin, so the password is seen to travel on stdin, never as an argument. Nothing real is
touched.

    .venv/bin/python -m pytest -q tests/test_password.py
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[2] / "stack"

FAKE_PODMAN = r"""#!/usr/bin/env bash
S="$FAKE_STATE"
case "$1" in
  inspect) cat "$S/status" 2>/dev/null || exit 125 ;;
  exec)    printf '%s\n' "$*" >> "$S/args"; cat > "$S/stdin"
           echo "password of ${!#} reset; they are told at their next sign-in" ;;
  *) exit 0 ;;
esac
"""


@pytest.fixture()
def auth(tmp_path):
    state, bin_, eco = tmp_path / "state", tmp_path / "bin", tmp_path / "eco"
    for d in (state, bin_, eco):
        d.mkdir()
    (state / "status").write_text("running\n")
    (bin_ / "podman").write_text(FAKE_PODMAN)
    (bin_ / "podman").chmod(0o755)

    def run(*args, stdin=""):
        return subprocess.run([str(STACK), *args], capture_output=True, text=True, input=stdin,
                              env={**os.environ, "AI_ECOSYSTEM": str(eco), "STACK_GPU": "none",
                                   "FAKE_STATE": str(state), "PATH": f"{bin_}:{os.environ['PATH']}"})
    return dict(run=run, state=state)


def test_the_password_goes_on_stdin_to_bifrost(auth):
    r = auth["run"]("password", "admin", stdin="a new long password\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "password of admin reset" in r.stdout
    args = (auth["state"] / "args").read_text()
    assert args.strip() == "exec -i jp-auth python -m bifrost.auth.server reset-password admin"
    assert "a new long password" not in args
    assert (auth["state"] / "stdin").read_text() == "a new long password\n"


def test_jp_auth_not_running_says_so(auth):
    (auth["state"] / "status").write_text("exited\n")
    r = auth["run"]("password", "admin", stdin="x\n")
    assert r.returncode == 1 and "jp-auth isn't running" in r.stdout
    assert not (auth["state"] / "args").exists()


def test_without_a_terminal_a_name_is_needed(auth):
    r = auth["run"]("password", stdin="x\n")
    assert r.returncode == 1 and "usage: stack password NAME" in r.stdout
    for bad in (("password", "a", "b"), ("password", "--all")):
        assert auth["run"](*bad).returncode == 1


def test_listed_in_help(auth):
    assert "stack password [NAME]" in auth["run"]("help").stdout
