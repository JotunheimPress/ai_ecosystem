"""The Postgres backend (postgres/start.sh). The refusals run against a fake podman; the rest
needs a real one and runs only with POSTGRES_LIVE=1, on scratch names and a scratch network:

    POSTGRES_LIVE=1 .venv/bin/python -m pytest -q tests/test_postgres.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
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


# ---- `stack` ----------------------------------------------------------------------------

STACK = START.parents[1] / "stack"


@pytest.fixture()
def stack(tmp_path):
    """`stack` in an empty ecosystem, with a podman that logs and an unreachable network."""
    eco, bin_, log = tmp_path / "eco", tmp_path / "bin", tmp_path / "log"
    eco.mkdir(), bin_.mkdir()
    for name, body in {"podman": f'echo "$*" >> {log}\ncase "$*" in *pg_isready*) exit ${{PG_READY:-0}};; esac\nexit 0\n',
                       "curl": "exit 7\n", "systemctl": "exit 1\n"}.items():
        (bin_ / name).write_text("#!/bin/sh\n" + body)
        (bin_ / name).chmod(0o755)

    def run(*args, **over):
        log.write_text("")
        r = subprocess.run([str(STACK), *args], text=True, capture_output=True, timeout=60,
                           env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "AI_ECOSYSTEM": str(eco),
                                "STACK_GPU": "none", **over})
        return r, log.read_text()
    return run, eco


def _apps(r):
    return {a["name"]: a for a in json.loads(r.stdout)["apps"]}


def test_not_set_up_postgres_is_required_and_down(stack, tmp_path):
    """Mimir is required (D-18): listed and down before it is set up, and starting it sets it up."""
    run, eco = stack
    r, _ = run("status", "--json")
    assert list(_apps(r)) == ["router", "postgres", "koboldcpp", "comfyui", "fortuna", "stackui"]
    assert not _apps(r)["postgres"]["up"]
    assert "Mimir, the database, is not set up" in run("doctor")[0].stdout
    _, log = run("down", "backends")
    assert "stop fortuna-local" in log and "stop postgres" not in log   # nothing of ours to stop
    home = tmp_path / "home"
    home.mkdir()
    r, _ = run("postgres", HOME=str(home))
    assert r.returncode == 0 and "setting it up" in r.stdout, r.stdout
    assert (eco / "postgres" / "clients").is_dir()
    assert (home / ".config" / "systemd" / "user" / "ai-stack-db-backup.timer").is_file()


def test_a_failed_setup_is_reported(stack):
    run, eco = stack
    (eco / "postgres").write_text("")         # a file where the state directory goes: mkdir fails
    r, _ = run("postgres")
    assert r.returncode == 1 and "could not be set up" in r.stdout


@pytest.mark.parametrize("target", ["all", "backends", "postgres"])
def test_install_sets_up_postgres(stack, tmp_path, target):
    run, eco = stack
    home = tmp_path / "home"
    home.mkdir()
    # `all` and `backends` also clone ComfyUI's custom nodes: no network in a unit test.
    (tmp_path / "bin" / "git").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "bin" / "git").chmod(0o755)
    run("install", target, HOME=str(home), POSTGRES_STATE=str(eco / "postgres"))
    assert (eco / "postgres" / "clients").is_dir()


def test_set_up_postgres_is_a_backend(stack):
    run, eco = stack
    (eco / "postgres").mkdir()
    a = _apps(run("status", "--json")[0])["postgres"]
    assert (a["group"], a["capability"], a["label"], a["up"]) == ("backend", "database", "Mimir", True)
    assert not _apps(run("status", "--json", PG_READY="1")[0])["postgres"]["up"]
    assert "already up" in run("postgres")[0].stdout


def test_off_leaves_postgres_and_down_stops_it(stack):
    run, eco = stack
    (eco / "postgres").mkdir()
    _, log = run("off")
    assert "stop fortuna-local" in log and "stop postgres" not in log
    _, log = run("down", "backends")
    assert log.index("stop fortuna-local") < log.index("stop postgres") < log.index("stop backend-router")


def test_db_is_reached_through_stack_and_never_from_the_dashboard(stack):
    run, eco = stack
    r, _ = run("db")
    assert r.returncode == 2 and "stack db add OWNER" in r.stderr
    r, _ = run("db", "list")
    assert r.returncode == 1 and "stack install postgres" in r.stderr
    (eco / "postgres" / "backups").mkdir(parents=True)
    (eco / "postgres" / "backups" / "a-1.dump.partial").touch()
    assert "1 failed database backup" in run("doctor")[0].stdout
    sys.path.insert(0, str(STACK.parent / "stack-ui" / "appcode"))
    from services import stackctl
    assert not [v for v in stackctl.VERBS.values() if v.argv[:1] == ["db"]]


def test_install_turns_daily_backups_on(stack, tmp_path):
    run, eco = stack
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / "bin" / "systemctl").write_text(f'#!/bin/sh\necho "$*" >> {tmp_path}/systemctl.log\nexit 0\n')
    run("install", "postgres", HOME=str(home))
    units = home / ".config" / "systemd" / "user"
    service = (units / "ai-stack-db-backup.service").read_text()
    assert f"ExecStart={STACK} db nightly" in service and "@SELF@/" not in service
    assert "03:30" in (units / "ai-stack-db-backup.timer").read_text()
    assert "--user enable --now ai-stack-db-backup.timer" in (tmp_path / "systemctl.log").read_text()


def test_doctor_warns_about_old_backups(stack):
    run, eco = stack
    (eco / "postgres" / "backups").mkdir(parents=True)
    (eco / "postgres" / "clients").mkdir()
    assert "last 48 hours" not in run("doctor")[0].stdout           # no owner, nothing to back up
    (eco / "postgres" / "clients" / "a.env").touch()
    dump = eco / "postgres" / "backups" / "a-20260101-033000.dump"
    dump.touch()
    assert "backed up in the last 48 hours" in run("doctor")[0].stdout
    old = time.time() - 49 * 3600
    os.utime(dump, (old, old))
    assert "no database backup in the last 48 hours" in run("doctor")[0].stdout


def test_nightly_is_skipped_while_postgres_is_down(stack):
    run, eco = stack
    (eco / "postgres").mkdir()
    r, log = run("db", "nightly", PG_READY="1")
    assert r.returncode == 0 and "skipped" in r.stdout and "pg_dump" not in log


def test_the_dashboard_has_a_database_card():
    src = (STACK.parent / "stack-ui" / "appcode" / "ui" / "dashboard.py").read_text()
    for line in ('"database": ("Database", "postgres:5432")', '("down", "postgres")', '("restart", "postgres")',
                 '_CAP_ORDER = ["text-service", "text", "image-sound", "decision", "database"]'):
        assert line in src


def test_the_stop_button_keeps_the_database():
    sys.path.insert(0, str(STACK.parent / "stack-ui" / "appcode"))
    from services import stackctl
    v = stackctl.VERBS["stop_backends"]
    assert (v.argv, v.mutating, v.target) == (["off"], True, None)
    ui = (STACK.parent / "stack-ui" / "appcode" / "stackui.py").read_text()
    button = ui.split('elif item == "downbk":')[1].split("elif item")[0]
    assert 'self.act("stop_backends"' in button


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
