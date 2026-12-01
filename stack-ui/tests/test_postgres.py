"""The Postgres backend (postgres/start.sh). The refusals run against a fake podman; the rest
needs a real one and runs only with POSTGRES_LIVE=1, on scratch names and a scratch network:

    POSTGRES_LIVE=1 .venv/bin/python -m pytest -q tests/test_postgres.py
"""
from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest

START = Path(__file__).resolve().parents[2] / "postgres" / "start.sh"
live = pytest.mark.skipif(os.environ.get("POSTGRES_LIVE") != "1", reason="POSTGRES_LIVE=1 to run")


def _run(env, *args):
    return subprocess.run([str(START), *args], env={**os.environ, **env}, text=True,
                          capture_output=True, timeout=400)


@pytest.fixture()
def fake(tmp_path):
    """A podman whose answers are files: $F/volume, $F/container, $F/label, $F/data."""
    f, bin_ = tmp_path / "f", tmp_path / "bin"
    f.mkdir(), bin_.mkdir()
    p = bin_ / "podman"
    p.write_text(f"""#!/bin/sh
echo "$*" >> {f}/log
case "$1 $2" in
  "volume exists") [ -e {f}/volume ] ;;
  "container exists") [ -e {f}/container ] ;;
  "inspect -f") case "$3" in *Labels*) cat {f}/label 2>/dev/null ;; *) echo running ;; esac ;;
  "run --rm") [ -e {f}/data ] ;;
  *) exit 0 ;;
esac
""")
    p.chmod(0o755)
    env = {"PATH": f"{bin_}:{os.environ['PATH']}", "POSTGRES_STATE": str(tmp_path / "state")}
    return env, f, tmp_path / "state"


def _log(f):
    return (f / "log").read_text() if (f / "log").exists() else ""


def test_not_set_up_is_refused(fake):
    env, f, _ = fake
    r = _run(env)
    assert r.returncode == 1 and "stack install postgres" in r.stderr
    assert "run -d" not in _log(f)


def test_a_missing_volume_is_never_replaced(fake):
    env, f, state = fake
    state.mkdir()
    for args in ((), ("--setup",)):
        r = _run(env, *args)
        assert r.returncode == 1 and "missing" in r.stderr
    assert "run -d" not in _log(f) and "volume create" not in _log(f)


def test_an_emptied_volume_is_not_initialised_again(fake):
    env, f, state = fake
    state.mkdir(), (state / "initialized").touch(), (f / "volume").touch()
    r = _run(env)
    assert r.returncode == 1 and "empty or unreadable" in r.stderr
    assert "run -d" not in _log(f)


def test_someone_elses_container_is_left_alone(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), (f / "container").touch()
    r = _run(env)
    assert r.returncode == 1 and "did not create" in r.stderr
    assert "\nstop" not in _log(f) and "\nrm" not in _log(f)


def test_our_container_is_stopped_before_it_is_removed(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), (f / "container").touch(), (f / "label").write_text("old\n")
    r = _run(env)
    assert r.returncode == 0, r.stderr
    log = _log(f)
    assert log.index("stop -t 60 postgres") < log.index("rm -f postgres") < log.index("run -d")
    assert (state / "initialized").exists()


def test_setup_puts_the_state_directory_last(fake):
    env, f, state = fake
    r = _run(env, "--setup")
    assert r.returncode == 0, r.stderr
    assert "volume create ai-stack-postgres" in _log(f)
    for d in (state, state / "clients", state / "backups"):
        assert d.stat().st_mode & 0o777 == 0o700


# ---- against a real podman -------------------------------------------------------------

@pytest.fixture()
def pg(tmp_path):
    n = f"pgtest-{uuid.uuid4().hex[:8]}"
    env = {"POSTGRES_STATE": str(tmp_path / "state"), "POSTGRES_CONTAINER": n,
           "POSTGRES_VOLUME": n, "POSTGRES_SECRET": n, "POSTGRES_NET": n}
    try:
        yield env, n
    finally:
        for c in (["rm", "-f", "-t", "5", n], ["volume", "rm", n], ["secret", "rm", n], ["network", "rm", n]):
            subprocess.run(["podman", *c], capture_output=True)


def _sql(n, sql):
    return subprocess.run(["podman", "exec", "-u", "postgres", n, "psql", "-XAtqc", sql],
                          text=True, capture_output=True, check=True).stdout.strip()


@live
def test_live_data_survives_recreate_and_kill(pg):
    env, n = pg
    for args in (("--setup",), ()):
        r = _run(env, *args)
        assert r.returncode == 0, r.stderr
    assert _run(env, "--check").returncode == 0
    _sql(n, "create extension vector; create table t (id int, v vector(2)); insert into t values (7, '[1,2]')")
    assert _run(env).returncode == 0                                        # recreated
    assert _sql(n, "select id, v from t") == "7|[1,2]"
    subprocess.run(["podman", "kill", "-s", "KILL", n], check=True, capture_output=True)
    assert _run(env).returncode == 0                                        # crash recovery
    assert _sql(n, "select id, v from t") == "7|[1,2]"
    assert _sql(n, "show data_checksums") == "on"


@live
def test_live_tcp_needs_the_password_and_nothing_is_published(pg):
    env, n = pg
    _run(env, "--setup")
    assert _run(env).returncode == 0
    image = subprocess.run(["podman", "inspect", "-f", "{{.ImageName}}", n], text=True,
                           capture_output=True).stdout.strip()
    r = subprocess.run(["podman", "run", "--rm", "--network", n, "-e", "PGPASSWORD=wrong", "--entrypoint",
                        "psql", image, "-h", "postgres", "-U", "postgres", "-c", "select 1"],
                       text=True, capture_output=True)
    assert r.returncode != 0 and "password authentication failed" in r.stderr
    assert subprocess.run(["podman", "port", n], text=True, capture_output=True).stdout.strip() == ""
    env_txt = subprocess.run(["podman", "inspect", n], text=True, capture_output=True).stdout
    assert "POSTGRES_PASSWORD=" not in env_txt
