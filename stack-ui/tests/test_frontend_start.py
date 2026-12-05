"""Starting a frontend: it is given the user data root, the stack creates the root (and only
the root), and a start script that fails says why. USER_DATA_ROOT_PLAN.md S-2."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[2] / "stack"


@pytest.fixture()
def eco(tmp_path):
    eco = tmp_path / "eco"
    app = eco / "demo"
    app.mkdir(parents=True)
    (app / "frontend.json").write_text(json.dumps({
        "repo": "demo", "port": 7890, "health": "http://127.0.0.1:1/health",
        "container": "demo", "start": "run.sh", "build": "build.sh"}))
    _script(app / "build.sh", "exit 0\n")   # the manifest is skipped without it
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "podman").write_text("#!/bin/sh\nexit 1\n")   # no containers, nothing to log
    (bin_ / "podman").chmod(0o755)
    return dict(dir=eco, app=app, bin=bin_, root=tmp_path / "home" / "jotunheimPress",
                seen=tmp_path / "seen")


def _script(path: Path, body: str):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run(eco, *args, root=None):
    (eco["root"].parent).mkdir(exist_ok=True)
    env = {**os.environ, "AI_ECOSYSTEM": str(eco["dir"]), "STACK_GPU": "none",
           "PATH": f"{eco['bin']}:{os.environ['PATH']}",
           "JOTUNHEIM_USER_ROOT": str(root or eco["root"])}
    return subprocess.run([str(STACK), *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, env=env, timeout=120)


def test_start_gets_the_root_and_the_stack_creates_only_the_root(eco):
    _script(eco["app"] / "run.sh",
            f'echo "$JOTUNHEIM_USER_ROOT" > {eco["seen"]}\n'
            'echo "statfs /somewhere: no such file or directory" >&2\nexit 125\n')
    out = _run(eco, "demo")
    assert out.returncode != 0
    assert eco["seen"].read_text().strip() == str(eco["root"])
    assert eco["root"].is_dir() and not (eco["root"] / "demo").exists()
    # The script's reason is shown, and the stack doesn't wait 30 s for its health.
    assert "its start script failed (exit 125)" in out.stdout
    assert "statfs /somewhere: no such file or directory" in out.stdout
    assert "demo did not start" in out.stdout


def test_only_the_last_20_lines_of_stderr(eco):
    _script(eco["app"] / "run.sh", 'for i in $(seq 1 30); do echo "line $i" >&2; done\nexit 1\n')
    out = _run(eco, "demo").stdout
    assert "line 11\n" in out and "line 30" in out and "line 10\n" not in out


def test_a_refused_root_starts_nothing(eco):
    _script(eco["app"] / "run.sh", f'touch {eco["seen"]}\n')
    out = _run(eco, "demo", root="/")
    assert out.returncode != 0 and "demo not started: the user data root / can't be used" in out.stdout
    assert not eco["seen"].exists()


def test_build_gets_the_root(eco):
    _script(eco["app"] / "run.sh", "exit 0\n")
    _script(eco["app"] / "build.sh", f'echo "$JOTUNHEIM_USER_ROOT" > {eco["seen"]}\n')
    # add and update run frontend_build after git work; call it alone, as they do.
    out = subprocess.run(
        ["bash", "-c", f'eval "$(sed -n "/^frontend_build() {{/,/^}}/p" {STACK})"; '
                       f'HOST_USER_ROOT={eco["root"]} frontend_build {eco["app"]} build.sh'],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert eco["seen"].read_text().strip() == str(eco["root"])
