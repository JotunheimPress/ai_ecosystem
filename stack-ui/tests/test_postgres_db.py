"""`stack db` (postgres/db.sh) against a real podman, on scratch names. Only with POSTGRES_LIVE=1,
like the live half of test_postgres.py, whose fixtures it uses."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from test_postgres import START, _run, _sql, live, pg  # noqa: F401

DB = START.parent / "db.sh"


def _db(env, *args):
    return subprocess.run([str(DB), *args], env={**os.environ, **env}, text=True, capture_output=True,
                          timeout=120, stdin=subprocess.DEVNULL)


def _ok(env, *args):
    r = _db(env, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _client(env, owner):
    f = Path(env["POSTGRES_STATE"]) / "clients" / f"{owner}.env"
    assert f.stat().st_mode & 0o777 == 0o600
    return dict(line.split("=", 1) for line in f.read_text().splitlines())


def _as(n, env, owner, sql, db=None):
    """SQL as that owner, over TCP from another container, as an app would."""
    c = _client(env, owner)
    image = subprocess.run(["podman", "inspect", "-f", "{{.ImageName}}", n], text=True,
                           capture_output=True).stdout.strip()
    return subprocess.run(["podman", "run", "--rm", "--network", n, "-e", "PGPASSWORD", "--entrypoint", "psql",
                           image, "-XAtq", "-v", "ON_ERROR_STOP=1", "-h", "postgres", "-U", owner,
                           "-d", db or c["PGDATABASE"], "-c", sql], text=True, capture_output=True,
                          env={**os.environ, "PGPASSWORD": c["PGPASSWORD"]})


@pytest.fixture()
def server(pg):  # noqa: F811
    env, n = pg
    for args in (("--setup",), ()):
        r = _run(env, *args)
        assert r.returncode == 0, r.stderr
    return env, n


@live
def test_owners_are_kept_apart(server):
    env, n = server
    for a in (("a", "--in", "shared"), ("b", "--in", "shared"), ("c",)):
        _ok(env, "add", *a)
    for o in "abc":
        r = _as(n, env, o, "create table t (v vector(2)); insert into t values ('[1,2]'); select v from t")
        assert r.returncode == 0 and r.stdout.strip() == "[1,2]", r.stderr
    assert "permission denied" in _as(n, env, "a", "select * from b.t").stderr
    assert "permission denied" in _as(n, env, "b", "select * from a.t").stderr
    assert "permission denied" in _as(n, env, "a", "create table public.x (i int)").stderr
    assert "permission denied" in _as(n, env, "c", "select 1", db="shared").stderr
    assert "permission denied" in _as(n, env, "a", "select 1", db="postgres").stderr
    assert [line.split()[:2] for line in _ok(env, "list").splitlines()] == [
        ["a", "shared"], ["b", "shared"], ["c", "c"]]

    before = _client(env, "a")
    _ok(env, "add", "a")                                              # again: nothing changes
    assert _client(env, "a") == before
    assert before["PGPASSWORD"] not in _ok(env, "show", "a")
    _ok(env, "rotate", "a")
    assert _client(env, "a")["PGPASSWORD"] != before["PGPASSWORD"]
    assert _as(n, env, "a", "select 1").returncode == 0
    assert "--in shared" in _db(env, "add", "shared").stderr          # never joins by accident
    for bad in ("postgres", "pg_x", "A", "a-b", 'a"; drop', "1a", "x" * 49):
        assert _db(env, "add", bad).returncode == 1
    r = _db(env, "drop", "a")
    assert r.returncode == 1 and "terminal" in r.stderr
    logs = subprocess.run(["podman", "logs", n], text=True, capture_output=True)
    for pw in (before["PGPASSWORD"], _client(env, "a")["PGPASSWORD"]):
        assert pw not in logs.stdout + logs.stderr


@live
def test_roles_and_databases_of_others_are_left_alone(server):
    env, n = server
    _sql(n, "create role theirs")
    _sql(n, "create database their_db")
    assert "did not create" in _db(env, "add", "theirs").stderr
    assert "did not create" in _db(env, "add", "a", "--in", "their_db").stderr
    assert _db(env, "drop", "theirs").returncode == 1
    assert _db(env, "backup", "their_db").returncode == 1


@live
def test_drop_takes_only_its_own(server):
    env, n = server
    state = Path(env["POSTGRES_STATE"])
    for a in (("a", "--in", "shared"), ("b", "--in", "shared")):
        _ok(env, "add", *a)
        assert _as(n, env, a[0], "create table t (i int); insert into t values (1)").returncode == 0

    def drop(owner, typed):      # `script` gives it a terminal
        return subprocess.run(["script", "-qec", f"{DB} drop {owner}", "/dev/null"], input=typed + "\n", text=True,
                              capture_output=True, env={**os.environ, **env}, timeout=120).stdout
    assert "not dropped" in drop("a", "yes")
    assert _as(n, env, "a", "select i from t").stdout.strip() == "1"
    subprocess.run(["sleep", "1.1"])                                  # backup names are per second
    assert "dropped 'a'" in drop("a", "a")
    assert _as(n, env, "b", "select i from t").stdout.strip() == "1"
    assert _sql(n, "select count(*) from pg_roles where rolname = 'a'") == "0"
    assert list((state / "backups").glob("shared-*.dump"))
    assert not (state / "clients" / "a.env").exists()
    assert len(list((state / "dropped").glob("a-*.env"))) == 1        # moved, not deleted
    subprocess.run(["sleep", "1.1"])
    assert "dropped 'b'" in drop("b", "b")
    assert _sql(n, "select count(*) from pg_database where datname = 'shared'") == "0"


@live
def test_backup_and_restore(server, tmp_path):
    env, n = server
    _ok(env, "add", "a")
    assert _as(n, env, "a", "create table t (i int, v vector(2)); insert into t values (7, '[1,2]')").returncode == 0
    f = Path(_ok(env, "backup", "a").strip())
    assert f.stat().st_mode & 0o777 == 0o600
    assert _as(n, env, "a", "drop table t").returncode == 0
    assert "already exists" in _db(env, "restore", str(f), "--as", "a").stderr
    _ok(env, "restore", str(f), "--as", "a_old")
    assert _as(n, env, "a", "select i, v from t", db="a_old").stdout.strip() == "7|[1,2]"
    assert _as(n, env, "a", "select to_regclass('t') is null").stdout.strip() == "t"    # live one untouched
    _ok(env, "add", "c")
    assert "permission denied" in _as(n, env, "c", "select 1", db="a_old").stderr

    bad = tmp_path / "bad.dump"
    bad.write_bytes(f.read_bytes()[: f.stat().st_size - 40])
    assert _db(env, "restore", str(bad), "--as", "broken").returncode == 1
    assert _sql(n, "select count(*) from pg_database where datname = 'broken'") == "0"
    subprocess.run(["sleep", "1.1"])
    assert "/a_old-" in _ok(env, "backup")                            # every database of the stack's
    assert "also owns data in: a_old" in _db(env, "drop", "a").stderr


@live
def test_shell_takes_piped_sql(server):
    env, _ = server
    r = subprocess.run([str(DB), "shell"], input="select 41 + 1 as n", text=True, capture_output=True,
                       env={**os.environ, **env}, timeout=30)
    assert r.returncode == 0 and "42" in r.stdout


@live
def test_use_switches_to_a_restored_database(server):
    env, n = server
    for a in (("a", "--in", "shared"), ("b", "--in", "shared"), ("c",)):
        _ok(env, "add", *a)
    for o in "ab":
        assert _as(n, env, o, "create table t (i int); insert into t values (1)").returncode == 0
    f = _ok(env, "backup", "shared").strip()
    assert _as(n, env, "a", "update t set i = 2").returncode == 0
    _ok(env, "restore", f, "--as", "shared_old")
    before = _client(env, "a")
    assert "no schema" in _db(env, "use", "c", "shared_old").stderr
    assert _db(env, "use", "a", "postgres").returncode == 1
    _ok(env, "use", "a", "shared_old")
    after = _client(env, "a")
    assert after["PGPASSWORD"] == before["PGPASSWORD"] and after["PGDATABASE"] == "shared_old"
    assert after["DATABASE_URL"] == f"postgresql://a:{before['PGPASSWORD']}@postgres:5432/shared_old"
    assert _as(n, env, "a", "select i from t").stdout.strip() == "1"
    assert ["a", "shared_old"] in [line.split()[:2] for line in _ok(env, "list").splitlines()]
    # b still has a copy in shared_old: dropping a must not take the database with it.
    _ok(env, "use", "a", "shared")
    _ok(env, "use", "a", "shared_old")
    _sql_in(n, "shared", "drop schema a cascade")
    _sql(n, "revoke all on database shared from a")
    subprocess.run(["sleep", "1.1"])
    out = subprocess.run(["script", "-qec", f"{DB} drop a", "/dev/null"], input="a\n", text=True,
                         capture_output=True, env={**os.environ, **env}, timeout=120).stdout
    assert "dropped 'a'" in out, out
    assert _as(n, env, "b", "select i from t", db="shared_old").stdout.strip() == "1"


def _sql_in(n, db, sql):
    subprocess.run(["podman", "exec", "-u", "postgres", n, "psql", "-XAtqd", db, "-c", sql], check=True,
                   capture_output=True)


@live
def test_nightly_keeps_the_newest_seven_and_touches_nothing_else(server, tmp_path):
    env, _ = server
    _ok(env, "add", "a")
    _ok(env, "add", "ab")
    b = Path(env["POSTGRES_STATE"]) / "backups"
    old = [b / f"a-202601{d:02}-033000.dump" for d in range(1, 10)]
    kept = [b / "gone-20260101-033000.dump", b / "a-20260101-033000.dump.partial", b / "a-notes.dump",
            b / "ab-20260101-033000.dump"]
    outside = tmp_path / "elsewhere.dump"
    for p in (*old, *kept, outside):
        p.write_text("x")
    (b / "a-20250101-033000.dump").symlink_to(outside)
    _ok(env, "nightly")
    assert sorted(p.name for p in old if p.exists()) == [p.name for p in old[3:]]      # 6 + tonight's
    assert all(p.exists() for p in (*kept, outside)) and (b / "a-20250101-033000.dump").is_symlink()
    subprocess.run(["sleep", "1.1"])
    _ok(env, "nightly")                                               # again: one more goes
    assert [p.name for p in old if p.exists()] == [p.name for p in old[4:]]


@live
def test_a_failed_nightly_backup_removes_nothing(server, tmp_path):
    env, _ = server
    _ok(env, "add", "a")
    b = Path(env["POSTGRES_STATE"]) / "backups"
    old = [b / f"a-202601{d:02}-033000.dump" for d in range(1, 10)]
    for p in old:
        p.write_text("x")
    real = subprocess.run(["which", "podman"], text=True, capture_output=True).stdout.strip()
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "podman").write_text(f'#!/bin/sh\ncase "$*" in *pg_dump*) exit 1;; esac\nexec {real} "$@"\n')
    (shim / "podman").chmod(0o755)
    r = _db({**env, "PATH": f"{shim}:{os.environ['PATH']}"}, "nightly")
    assert r.returncode == 1 and all(p.exists() for p in old)


@live
def test_restore_needs_the_owner(server):
    env, n = server
    _ok(env, "add", "a")
    f = _ok(env, "backup", "a").strip()
    _sql(n, "drop database a")
    _sql(n, "drop role a")
    assert "stack db add a" in _db(env, "restore", f, "--as", "back").stderr
    assert _sql(n, "select count(*) from pg_database where datname = 'back'") == "0"


@live
def test_a_failed_backup_replaces_nothing(server, tmp_path):
    env, _ = server
    _ok(env, "add", "a")
    good = Path(_ok(env, "backup", "a").strip())
    data = good.read_bytes()
    real = subprocess.run(["which", "podman"], text=True, capture_output=True).stdout.strip()
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "podman").write_text(f'#!/bin/sh\ncase "$*" in *pg_dump*) echo part; exit 1;; esac\nexec {real} "$@"\n')
    (shim / "podman").chmod(0o755)
    subprocess.run(["sleep", "1.1"])
    r = _db({**env, "PATH": f"{shim}:{os.environ['PATH']}"}, "backup", "a")
    assert r.returncode == 1 and "earlier backups are untouched" in r.stderr
    assert good.read_bytes() == data
    assert list(good.parent.glob("*.dump")) == [good] and len(list(good.parent.glob("*.partial"))) == 1


@live
def test_it_works_where_podman_cannot_resolve_user_names(server, tmp_path):
    """Some machines' podman finds no user by name in `exec -u`, only by number (#98)."""
    env, n = server
    real = subprocess.run(["which", "podman"], text=True, capture_output=True).stdout.strip()
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "podman").write_text(f'''#!/bin/bash
if [ "$1" = exec ]; then
  prev=; for a; do
    [[ $prev == -u && ! $a =~ ^[0-9:]+$ ]] && {{ echo "Error: unable to find user $a" >&2; exit 126; }}
    prev=$a
  done
fi
exec {real} "$@"
''')
    (shim / "podman").chmod(0o755)
    env = {**env, "PATH": f"{shim}:{os.environ['PATH']}"}
    _ok(env, "add", "a")
    assert _as(n, env, "a", "create table t (i int); insert into t values (7)").returncode == 0
    _ok(env, "rotate", "a")
    f = _ok(env, "backup", "a").strip()
    _ok(env, "restore", f, "--as", "back")
    _ok(env, "use", "a", "back")
    assert _as(n, env, "a", "select i from t").stdout.strip() == "7"
    r = subprocess.run([str(DB), "shell", "back"], env={**os.environ, **env}, text=True,
                       capture_output=True, timeout=60, input="select current_user;")
    assert r.returncode == 0 and "postgres" in r.stdout, r.stderr
    _ok(env, "nightly")
