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
    """A podman whose answers are files: $F/volume, $F/container-NAME, $F/label-NAME, $F/data;
    $F/engine-down makes `container exists` and `ps` fail as an unreachable engine does (125), and
    $F/rename-fails makes `rename` fail."""
    f, bin_ = tmp_path / "f", tmp_path / "bin"
    f.mkdir(), bin_.mkdir()
    p = bin_ / "podman"
    p.write_text(f"""#!/bin/sh
echo "$*" >> {f}/log
case "$1 $2" in
  "volume exists") [ -e {f}/volume ] ;;
  "container exists") [ -e {f}/engine-down ] && exit 125; [ -e {f}/container-$3 ] ;;
  "inspect -f") case "$3" in *Labels*) [ -e {f}/inspect-fails ] && exit 125; cat {f}/label-$4 2>/dev/null || true ;;
                  *Networks*) cat {f}/networks-$4 2>/dev/null || true ;; *) echo running ;; esac ;;
  "run --rm") [ -e {f}/data ] ;;
  "exec postgres"*) case "$*" in *"id -u postgres"*) [ -e {f}/no-user ] || echo 70:71 ;; esac ;;
  "ps -a") [ -e {f}/engine-down ] && exit 125
           case "$*" in *Labels*) exit 125 ;; esac      # as podman 6 does: not a map there
           for c in {f}/container-*; do [ -e "$c" ] || continue; n=${{c##*/container-}}
             echo "$n"; done ;;
  *) if [ "$1" = rename ]; then
       [ -e {f}/rename-fails ] && exit 1
       mv {f}/container-$2 {f}/container-$3; [ -e {f}/label-$2 ] && mv {f}/label-$2 {f}/label-$3
     fi
     exit 0 ;;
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
    state.mkdir(), (f / "volume").touch(), (f / "container-postgres-local").touch()
    r = _run(env)
    assert r.returncode == 1 and "did not create" in r.stderr
    assert "\nstop" not in _log(f) and "\nrm" not in _log(f)


def test_our_container_is_stopped_before_it_is_removed(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), (f / "container-postgres-local").touch()
    (f / "label-postgres-local").write_text("old\n")
    r = _run(env)
    assert r.returncode == 0, r.stderr
    log = _log(f)
    assert log.index("stop -t 60 postgres-local") < log.index("rm -f postgres-local") < log.index("run -d")
    assert "--name postgres-local" in log and "--network-alias postgres" in log
    assert (state / "initialized").exists()


# ---- the move from the old name, `postgres` (names.sh, D-19) ----------------------------

def _old_container(f, ours=True):
    (f / "container-postgres").touch()
    if ours:
        (f / "label-postgres").write_text("old\n")


ACTS = ("rename", "stop", "rm", "kill", "start")


def _acts_on(log, name):
    return [ln for ln in log.splitlines() if ln.split()[:1] and ln.split()[0] in ACTS
            and (ln.split()[-1] == name or (ln.startswith("rename") and f" {name} " in ln + " "))]


def test_a_check_only_looks(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    r = _run(env, "--check")
    assert r.returncode == 1 and "still named postgres — stack install postgres renames it" in r.stdout
    assert not _acts_on(_log(f), "postgres") and not (state / ".lock").exists()


def test_install_renames_ours_while_it_runs(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    r = _run(env, "--setup")
    assert r.returncode == 0 and "now postgres-local (was postgres)" in r.stdout, r.stderr
    log = _log(f)
    assert "rename postgres postgres-local" in log and "stop" not in log and "run -d" not in log
    (f / "log").unlink()
    _run(env, "--setup")
    assert "rename" not in _log(f)                                     # nothing left to move


def test_a_start_moves_it_to_the_new_name(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    r = _run(env)
    assert r.returncode == 0, r.stderr
    log = _log(f)
    assert log.index("stop -t 60 postgres\n") < log.index("rm -f postgres\n") < log.index("run -d")
    assert "--name postgres-local" in log and "--name postgres " not in log


def test_someone_elses_postgres_is_never_renamed_or_stopped(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f, ours=False)
    for args in (("--setup",), ()):
        assert _run(env, *args).returncode == 0
    log = _log(f)
    assert not _acts_on(log, "postgres") and "--name postgres-local" in log


def test_a_failed_rename_waits_for_the_next_start(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f), (f / "rename-fails").touch()
    r = _run(env, "--setup")
    assert r.returncode == 0 and "its next start moves it" in r.stderr
    assert (f / "container-postgres").exists() and "stop" not in _log(f)


def test_someone_elses_postgres_local_leaves_ours_where_it_is(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f), (f / "container-postgres-local").touch()
    assert "Mimir stays postgres" in _run(env, "--check").stdout
    r = _run(env, "--setup")
    assert r.returncode == 0 and "in the way" in r.stderr
    r = _run(env)
    assert r.returncode == 0 and "in the way" in r.stderr, r.stderr
    log = _log(f)
    assert "rename" not in log and "--name postgres " in log
    assert not _acts_on(log, "postgres-local")


def test_ours_under_both_names_keeps_the_new_one_and_stops_the_old_first(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    (f / "container-postgres-local").touch(), (f / "label-postgres-local").write_text("old\n")
    assert "old container postgres is still there" in _run(env, "--check").stdout
    r = _run(env)
    assert r.returncode == 0 and "in the way" not in r.stderr, r.stderr
    log = _log(f)
    assert log.index("stop -t 60 postgres\n") < log.index("rm -f postgres\n") < log.index("run -d")
    assert "--name postgres-local" in log and "--name postgres " not in log


def test_a_busy_lock_moves_and_starts_nothing(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    lock = open(state / ".lock", "a")
    try:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
        for args in (("--setup",), ()):
            r = _run(env | {"POSTGRES_LOCK_WAIT": "0"}, *args)
            assert r.returncode == 1 and "another stack command" in r.stderr
        assert "rename" not in _log(f) and "run -d" not in _log(f)
        assert "still named postgres" in _run(env, "--check").stdout    # a check doesn't wait
    finally:
        lock.close()


def test_no_podman_process_inherits_the_lock(fake):
    """podman may leave processes behind (conmon, the rootless pause process): none may get the
    lock's file, or it would stay locked for as long as they live."""
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    bin_ = Path(env["PATH"].split(":")[0])
    src = (bin_ / "podman").read_text()
    probe = f'ls -l /proc/$$/fd | grep -q "/.lock$" && echo "inherited $1" >> {f}/log\n'
    (bin_ / "podman").write_text(src.replace('echo "$*" >>', probe + 'echo "$*" >>', 1))
    for args in (("--setup",), ()):
        assert _run(env, *args).returncode == 0
    assert "inherited" not in _log(f) and "run -d" in _log(f)


def test_someone_elses_postgres_local_is_never_used_as_mimir(fake):
    env, f, state = fake
    state.mkdir(), (f / "container-postgres-local").touch()
    for verb in ("list", "nightly"):
        subprocess.run([str(START.parent / "db.sh"), verb], env={**os.environ, **env}, text=True,
                       capture_output=True, timeout=60)
    assert "exec" not in _log(f)


def test_start_holds_the_lock_while_it_runs(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch()
    probe = f"flock -n {state / '.lock'} true && echo free >> {f}/log || echo held >> {f}/log"
    (f / "probe").write_text(probe)
    bin_ = Path(env["PATH"].split(":")[0])
    src = (bin_ / "podman").read_text()
    (bin_ / "podman").write_text(src.replace('echo "$*" >>', f'case "$1" in run) sh {f}/probe ;; esac\necho "$*" >>', 1))
    assert _run(env).returncode == 0
    assert "held" in _log(f) and "free" not in _log(f)


def test_someone_elses_postgres_on_the_network_is_reported(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f, ours=False)
    (f / "networks-postgres").write_text("podman ai-net \n")
    assert "may reach it" in _run(env, "--check").stdout
    r = _run(env)
    assert r.returncode == 0 and "may reach it" in r.stderr
    (f / "networks-postgres").write_text("podman\n")
    assert "may reach it" not in _run(env, "--check").stdout


def test_db_finds_ours_under_the_old_name(fake):
    env, f, state = fake
    state.mkdir(), _old_container(f)
    subprocess.run([str(START.parent / "db.sh"), "list"], env={**os.environ, **env}, text=True,
                   capture_output=True, timeout=60)
    log = _log(f)
    assert "exec -i -u 70:71 postgres psql" in log and "rename" not in log


def test_db_stops_when_the_containers_postgres_user_is_unknown(fake):
    env, f, state = fake
    state.mkdir(), _old_container(f), (f / "no-user").touch()
    r = subprocess.run([str(START.parent / "db.sh"), "list"], env={**os.environ, **env}, text=True,
                       capture_output=True, timeout=60)
    assert r.returncode == 1 and "couldn't find the postgres user" in r.stderr
    assert "psql" not in _log(f)


def test_an_unreachable_engine_changes_nothing(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f), (f / "engine-down").touch()
    _run(env, "--check"), _run(env, "--setup")
    r = _run(env)
    assert r.returncode == 1 and "podman did not answer" in r.stderr
    assert not _acts_on(_log(f), "postgres") and "run -d" not in _log(f)


def test_a_failed_inspect_changes_nothing(fake):
    """Ours is there but podman doesn't say whose it is: a start must not run a second server."""
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), (f / "data").touch(), (f / "inspect-fails").touch()
    (f / "container-postgres").touch(), (f / "label-postgres").write_text("old")
    r = _run(env)
    assert r.returncode == 1 and "podman did not answer" in r.stderr
    assert not any(l.startswith(("run -d", "stop", "rm", "rename")) for l in _log(f).splitlines())


def test_scratch_names_never_touch_the_real_container(fake):
    env, f, state = fake
    state.mkdir(), (f / "volume").touch(), _old_container(f)
    for args in (("--setup",), ()):
        r = _run({**env, "POSTGRES_CONTAINER": "scratch"}, *args)
        assert r.returncode == 0, r.stderr
    log = _log(f)
    assert not _acts_on(log, "postgres") and "exec postgres " not in log
    assert "--name scratch" in log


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
    for name, body in {"podman": f'echo "$*" >> {log}\ncase "$*" in *pg_isready*) exit ${{PG_READY:-0}};;\n'
                                  f'  "ps -a"*) echo postgres-local;; "inspect -f"*Labels*) echo x;; esac\nexit 0\n',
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
    assert "stop fortuna-local" in log and "stop postgres-local" not in log   # nothing of ours to stop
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
    assert "stop fortuna-local" in log and "stop postgres-local" not in log
    _, log = run("down", "backends")
    assert log.index("stop fortuna-local") < log.index("stop postgres-local") < log.index("stop backend-router")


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


def test_install_postgres_without_a_gpu_succeeds(stack, tmp_path):
    """The database uses no GPU; the GPU backends still need one."""
    run, eco = stack
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / "bin" / "systemctl").write_text("#!/bin/sh\nexit 0\n")
    r, _ = run("install", "postgres", HOME=str(home))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no GPU found" in r.stdout and "doesn't need a GPU" in r.stdout
    assert "install complete" in r.stdout and "start it with: stack postgres" in r.stdout
    (tmp_path / "bin" / "nvidia-smi").write_text("#!/bin/sh\nexit 1\n")      # a broken driver, the same
    (tmp_path / "bin" / "nvidia-smi").chmod(0o755)
    r, _ = run("install", "postgres", HOME=str(home), STACK_GPU="nvidia")
    assert r.returncode == 0 and "nvidia-smi failed" in r.stdout, r.stdout + r.stderr
    (tmp_path / "bin" / "systemctl").write_text("#!/bin/sh\nexit 1\n")       # its own warnings still count
    r, _ = run("install", "postgres", HOME=str(home))
    assert "1 item(s) need you" in r.stdout and "daily backups not on" in r.stdout


@pytest.mark.parametrize("target", ["router", "oracle", "stackui", "service", "path"])
def test_install_of_what_uses_no_gpu_succeeds_without_one(stack, tmp_path, target):
    run, eco = stack
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / "bin" / "systemctl").write_text("#!/bin/sh\nexit 0\n")
    r, _ = run("install", target, HOME=str(home), ORACLE_STATE=str(eco / "oracle"))
    assert r.returncode == 0 and "install failed" not in r.stdout, r.stdout + r.stderr
    assert "no GPU found" in r.stdout and f"{target} doesn't need a GPU" in r.stdout


@pytest.mark.parametrize("target", ["koboldcpp", "comfyui", "fortuna", "backends"])
def test_install_of_a_gpu_backend_without_one_fails(stack, tmp_path, target):
    run, eco = stack
    home = tmp_path / "home"
    home.mkdir()
    (tmp_path / "bin" / "git").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "bin" / "git").chmod(0o755)
    r, _ = run("install", target, HOME=str(home), POSTGRES_STATE=str(eco / "postgres"), ORACLE_STATE=str(eco / "oracle"))
    assert r.returncode == 1 and "install failed" in r.stdout and "doesn't need a GPU" not in r.stdout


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


@live
def test_live_the_old_name_moves_while_it_runs_and_keeps_its_data(pg):
    env, n = pg
    old = f"{n}-old"
    try:
        for args in (("--setup",), ()):
            r = _run({**env, "POSTGRES_CONTAINER": old}, *args)
            assert r.returncode == 0, r.stderr
        _sql(old, "create table t (id int); insert into t values (7)")
        started = subprocess.run(["podman", "inspect", "-f", "{{.State.StartedAt}}", old], text=True,
                                 capture_output=True).stdout
        new = {**env, "POSTGRES_LEGACY_CONTAINER": old}
        assert "still named" in _run(new, "--check").stdout                 # a check only looks
        assert subprocess.run(["podman", "container", "exists", old]).returncode == 0
        r = _run(new, "--setup")
        assert r.returncode == 0 and "now " + n in r.stdout, r.stdout + r.stderr
        assert _run(new, "--check").returncode == 0                         # moved, current config
        assert subprocess.run(["podman", "container", "exists", old]).returncode == 1
        assert subprocess.run(["podman", "inspect", "-f", "{{.State.StartedAt}}", n], text=True,
                              capture_output=True).stdout == started     # not restarted
        assert _sql(n, "select id from t") == "7"
        image = subprocess.run(["podman", "inspect", "-f", "{{.ImageName}}", n], text=True,
                               capture_output=True).stdout.strip()
        r = subprocess.run(["podman", "run", "--rm", "--network", n, "--entrypoint", "pg_isready", image,
                            "-h", "postgres"], text=True, capture_output=True)
        assert r.returncode == 0, r.stdout + r.stderr                     # the alias still answers
        assert _run(new).returncode == 0                                    # and it recreates under n
        assert _sql(n, "select id from t") == "7"
    finally:
        subprocess.run(["podman", "rm", "-f", "-t", "5", old], capture_output=True)


def _stack_podman(tmp_path, body):
    (tmp_path / "bin" / "podman").write_text(f"""#!/bin/sh
echo "$*" >> {tmp_path / "log"}
case "$1 $2" in
{body}
esac
exit 0
""")


def test_stack_finds_ours_under_the_old_name_and_moves_nothing(stack, tmp_path):
    run, eco = stack
    (eco / "postgres").mkdir()
    _stack_podman(tmp_path, "  \"ps -a\") echo postgres ;;\n  \"inspect -f\") echo x ;;")
    _, out = run("status", "--json")
    assert "exec postgres pg_isready" in out and "exec postgres-local" not in out
    assert "rename" not in out
    _, out = run("down", "postgres")
    assert "stop postgres\n" in out and "stop postgres-local" not in out


def test_stack_never_stops_someone_elses_container(stack, tmp_path):
    run, eco = stack
    (eco / "postgres").mkdir()
    _stack_podman(tmp_path, "  \"ps -a\") printf 'postgres-local\\npostgres\\n' ;;")
    _, out = run("down", "backends")
    assert "stop fortuna-local" in out and "stop postgres" not in out


def test_stack_never_takes_someone_elses_postgres_local_for_mimir(stack, tmp_path):
    run, eco = stack
    (eco / "postgres").mkdir()
    _stack_podman(tmp_path, "  \"ps -a\") echo postgres-local ;;")
    r, out = run("status", "--json")
    assert not _apps(r)["postgres"]["up"] and "pg_isready" not in out


def test_stack_stops_it_under_the_lock(stack, tmp_path):
    """No rename can come between finding Mimir and stopping it."""
    run, eco = stack
    (eco / "postgres").mkdir()
    lock = eco / "postgres" / ".lock"
    _stack_podman(tmp_path, f"""  "ps -a") echo postgres ;;
  "inspect -f") echo x ;;
  "stop postgres") flock -n {lock} true && echo free >> {tmp_path / "log"} || echo held >> {tmp_path / "log"} ;;""")
    _, out = run("down", "postgres")
    assert "stop postgres\nheld" in out and "free" not in out
    assert subprocess.run(["flock", "-n", str(lock), "true"]).returncode == 0     # released after


def test_stack_follows_it_to_its_new_name_after_a_start(stack, tmp_path):
    """`stack postgres` with ours stopped under the old name: start.sh starts it as
    postgres-local, and stack then asks that one whether it is up."""
    run, eco = stack
    (eco / "postgres").mkdir()
    m = tmp_path / "moved"
    _stack_podman(tmp_path, f"""  "ps -a") if [ -e {m} ]; then echo postgres-local; else echo postgres; fi ;;
  "run -d") touch {m} ;;
  "exec postgres") exit 1 ;;
  "exec postgres-local") [ -e {m} ]; exit $? ;;
  "inspect -f") echo x ;;""")
    r, out = run("postgres")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "--name postgres-local" in out and "exec postgres-local pg_isready" in out


def test_no_frontend_may_take_mimirs_names():
    src = STACK.read_text()
    line = next(ln for ln in src.splitlines() if "local builtin_names=" in ln)
    assert " postgres " in line and " postgres-local " in line


@live
def test_live_an_install_and_a_start_at_once_leave_one_server(pg):
    import threading
    env, n = pg
    old = f"{n}-old"
    try:
        for args in (("--setup",), ()):
            assert _run({**env, "POSTGRES_CONTAINER": old}, *args).returncode == 0
        _sql(old, "create table t (id int); insert into t values (7)")
        new = {**env, "POSTGRES_LEGACY_CONTAINER": old}
        results = {}
        threads = [threading.Thread(target=lambda k=k, a=a: results.__setitem__(k, _run(new, *a)))
                   for k, a in (("setup", ("--setup",)), ("start", ()))]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert results["start"].returncode == 0, results["start"].stderr
        assert results["setup"].returncode == 0, results["setup"].stderr
        running = subprocess.run(["podman", "ps", "--format", "{{.Names}}"], text=True,
                                 capture_output=True).stdout.split()
        assert n in running and old not in running
        assert _sql(n, "select id from t") == "7"
        lock = str(Path(env["POSTGRES_STATE"]) / ".lock")
        assert subprocess.run(["flock", "-n", lock, "true"]).returncode == 0   # not held by the container
    finally:
        subprocess.run(["podman", "rm", "-f", "-t", "5", old], capture_output=True)
