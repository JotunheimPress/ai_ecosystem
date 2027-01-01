# Mimir — the shared database (Postgres)

Branded **Mimir** wherever a person reads it (dashboard card, `stack status`); `postgres`,
`postgres:5432` and `postgres/` stay the names you type and the code uses.

PostgreSQL 18 + pgvector for frontends and services on `ai-net`, as `postgres:5432`. Required
(D-18): `stack install` (all, backends or postgres) sets it up, and so does `stack up` (or `stack
postgres`) on a machine updated without it; until then it shows as down. Plan and decisions: `POSTGRES_PLAN.md`.

- **`start.sh --setup`** pulls the image and creates the volume, the superuser secret and
  `$ECO/postgres/`; the directory comes last, because its existence means "set up".
- **`start.sh`** recreates the container and waits for TCP connections (up to 120 s: crash
  recovery). **`--check`** is read-only.
- **It never creates an empty database where data was.** Set up but no volume → refused. Started
  before (`$ECO/postgres/initialized`) but no `PG_VERSION` in the volume → refused.
- **Its container is `postgres-local`** (D-19), like the other backends' `*-local`; apps reach it by
  its network alias `postgres` on ai-net. It was `postgres` until 2026-12, a name people give their
  own databases. `names.sh` (sourced by `stack`, `start.sh` and `db.sh`) finds where ours is in one
  read-only podman call (`pg_resolve`): the new name if ours is there, else the old one if ours is
  there, else the new one. **Only `start.sh` moves it:** `--setup` (`stack install postgres`) renames
  it while it runs; any start creates it as `postgres-local` after stopping the old one, so never two
  servers on one volume. Everyday commands (status, `stack db`, backups, `--check`) only look, and
  `--check` (so `stack doctor`) says when it is still under the old name. `stack` looks again after
  `start.sh` runs and before it stops Mimir, and stops only containers of ours. If someone else's
  `postgres-local` is in the way, ours stays under the old name. Only the real names: with
  `POSTGRES_CONTAINER` set there is no old name unless `POSTGRES_LEGACY_CONTAINER` is set too, so a
  test can never take the real one.
- **One command at a time** moves or starts it: `$ECO/postgres/.lock` (flock), held by `start.sh`
  (`--setup` and a start) to its end; `--check` never takes it. `podman run -d` gets the lock's
  file closed (`{PG_LOCK_FD}>&-`), or podman's monitor would hold it for the container's life.
  `POSTGRES_LOCK_WAIT` shortens the wait, for tests.
- **Someone else's `postgres` on ai-net** answers the same name as Mimir's alias: `start.sh` warns,
  and `--check` (so `stack doctor`) reports it.
- **It replaces only its own container**, known by the `ai-stack.config` label.
- **Stop before remove**, 60 s: `podman rm -f` alone can kill it mid-write.
- **No host port, no router.** People get in with `podman exec`, over the socket.
- **The volume mounts at `/var/lib/postgresql`** (18's layout), never `.../data`.
- **The image is pinned by digest.** A new minor: change the digest. A new major can't read the
  data: dump and restore. Text sorts by the builtin `C.UTF-8`, so a C library change in the image
  can't corrupt indexes; an app that wants language sorting names an ICU collation.
- **`db.sh` is `stack db`** (terminal only): owners, backups, restore. What is the stack's is recorded
  in Postgres comments, and nothing else is touched. Passwords go in on stdin and come out only in
  `$ECO/postgres/clients/OWNER.env` (600). It deletes only old backups: a dropped owner's settings
  move to `dropped/`, a failed backup stays `.partial`, which `stack doctor` reports.
  It runs as the container's postgres user by number (`PG_UID`), never `-u postgres`: on some machines
  podman can't resolve user names in `exec` (#98).
- **Daily backups:** `ai-stack-db-backup.timer` (templates at the repo root, installed and enabled by
  `stack install postgres`) runs `stack db nightly` at 03:30. A database is pruned to its newest 7 only
  after its own new backup succeeded; backups made by hand count. Skipped while Postgres is down.
- **Restore makes a new database;** the owner's client file still names the old one until
  `stack db use OWNER DATABASE`.
- `POSTGRES_STATE|CONTAINER|LEGACY_CONTAINER|VOLUME|SECRET|NET` override every name, for tests.

Tests: `stack-ui/tests/test_postgres.py`, `test_postgres_db.py`; the live ones need `POSTGRES_LIVE=1`.
