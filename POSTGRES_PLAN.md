# Postgres: a shared database backend

Status: approved 2026-12-01

AI Ecosystem gains a PostgreSQL backend that any frontend or service on `ai-net` can use, each with
its own login and its own data. Today every app keeps JSON files or its own SQLite. The stack
starts, checks, backs up and restores it. Moving any app's data onto it is that app's own work.

## Today

- Backends are `reg` rows and `BACKENDS` in `stack:99-117`; adding one touches `start_app` (1019),
  `backend_wanted` (1332), `cmd_install` (1827), `cmd_doctor` (1865), `CAP` (141), `LABEL`.
- Health is an HTTP GET for every app (`is_up`, 963). Postgres doesn't speak HTTP.
- A `LOCAL_PROBE` row means "reached through the router" (`start_one`, 1150), so Postgres gets none.
- `start_one` prints `http://localhost:PORT` for anything that comes up.
- `stack off` is `down backends` (1402); the systemd unit's `ExecStop` is also `down backends`.
- `stop_app` uses `podman stop`, 10 s by default. The unit sets no `TimeoutStopSec`.
- `stack frontend remove` deletes a frontend's folder and, with it, all its data (852).
- The dashboard draws a card per capability from `_CAPS` (`stack-ui/appcode/ui/dashboard.py:51`);
  the catalog accepts only known `needs` (`CAPS`, `stack:376`).
- `stack` and the wiki have no backup of any kind.
- Must not touch: the router, the GPU logic, ComfyUI, KoboldCPP, Fortuna, the `status --json` shape.

## Decisions

- **D-1: PostgreSQL as an ai-stack backend, shared by several frontends.** (user)
- **D-2: `docker.io/pgvector/pgvector:0.8.7-pg18-bookworm`, pinned by digest**
  `sha256:38681dc6eaf55308e2a4c6de392d131652dcfac70e1263e35cd9b5ea3fe39782`. 18, not 19: 19.0 is
  two weeks old and 18 is supported to 2030-11. pgvector because apps will store embeddings. If
  wrong: a dump and restore. (Claude)
- **D-3: Named volume `ai-stack-postgres` at `/var/lib/postgresql`.** PostgreSQL 18 images keep data
  in `18/docker` below it; mounting the old `/data` path is wrong for 18. (Claude)
- **D-4: Reached only on `ai-net`, as `postgres:5432`. No host port, not through the router.** The
  router is HTTP; nothing on the host needs it, and `stack db shell` covers people. If wrong: one
  `-p 127.0.0.1:…` line. (Claude)
- **D-5: Set up on request, with `stack install postgres`.** *Replaced by D-18 (2026-12-11).* It is not part of `install all`, and
  `stack up` skips it until then, so an upgrade doesn't give everyone a database they don't use.
  The marker is the directory `$ECO/postgres/`. (Claude)
- **D-6: An *owner* is a login role with its own schema, inside a database.** By default the
  database has the owner's name. `--in DATABASE` puts several owners in one database, one schema
  each. No owner can read another's schema; they use each other's APIs. (Claude, generalising
  the one-schema-one-role-per-service decision made earlier by the user)
- **D-7: Apps run their own migrations.** The stack creates role, database, schema and the `vector`
  extension, and nothing inside the schema. (user, earlier)
- **D-8: The superuser is never given to an app.** Its password is a podman secret. Each owner's
  connection settings are a file in `$ECO/postgres/clients/`, directory 700, file 600. This
  isolates apps from each other's mistakes; it can't stop a hostile frontend, which already runs
  code as the same user. (Claude)
- **D-9: `stack off` leaves Postgres running.** It uses no GPU, and stopping it would break open
  frontends. `stack down backends`, `down postgres` and shutdown stop it. If wrong: one line. (Claude)
- **D-10: Restore never overwrites.** It always makes a new database. (Claude)
- **D-11: Database commands are terminal-only.** The dashboard shows state, start, stop and logs. (Claude)
- **D-15: The dashboard's Stop backends button runs `stack off`,** so it leaves Postgres running too. (user)
- **D-12: The catalog capability is `database`, the label "Database".** (Claude)
- **D-18: Mimir is required** (2026-12-11, replaces D-5). `install all` and `install backends` set
  it up; it is always a backend, so before it is set up it shows as down and `stack doctor` warns,
  and `stack up` (or `stack postgres`) sets it up first, so an updated machine needs no step. Not set up still means no container of ours: status reads it down and
  `down` doesn't stop a container of that name (D-14). (user; how, Claude)

## Open questions

- ~~Q-1: automatic backups?~~ Answered 2026-12-01 (user): daily at 03:30, keeping 7 per database.
- ~~Q-2: which machine?~~ Answered 2026-12-01 (user): the one this checkout is on. S-7 still asks
  before it changes running services.

- ~~Q-3: how does an owner switch to a restored database?~~ Answered 2026-12-01 (user): `stack db use OWNER
  DATABASE`, built with S-6.

## Steps

### [x] S-1: `postgres/start.sh` starts a healthy server that survives being recreated
- Files: `postgres/start.sh`, `postgres/CLAUDE.md`, `stack-ui/tests/test_postgres.py`
- Interfaces: container `postgres` with alias `postgres` on `ai-net`; `start.sh --check` (read-only
  line, exit 0 when current). State in `$ECO/postgres/`, `POSTGRES_STATE` for tests. The container,
  volume and secret names take overrides too, so tests never touch the real ones.
- Values: `--restart=on-failure:5`, `--stop-timeout 60`, `--shm-size 256m`, SCRAM for every TCP
  login from ai-net; health `pg_isready -h 127.0.0.1` (TCP, because the image's first-run
  server listens only on a socket). Superuser secret `ai-stack-postgres`, mounted readable by the
  `postgres` uid only, never in argv or the environment.
- Check: on scratch names, create a table, recreate the container, read the row back.
- Needs: nothing
- Done 2026-12-01: `POSTGRES_LIVE=1 pytest tests/test_postgres.py` → 8 passed (recreate, SIGKILL recovery,
  wrong password refused, no published port). Only this host was tried, not the other profile.

### [x] S-2: `stack` knows the backend
- Files: `stack`, `.gitignore` if needed, `stack-ui/tests/test_postgres.py`
- Interfaces: `postgres` in `BACKENDS` after `router`; `CAP[postgres]=database`; `stack postgres`,
  `restart`, `logs`, `down postgres`; `stack install postgres`; a `stack doctor` line.
- Values: health is `podman exec` + `pg_isready`, bounded at 3 s; the up line says
  `postgres:5432 on ai-net`. Not set up → left out of `status`, skipped by `up`, refused by
  `stack postgres` with "stack install postgres". `install` pulls the image.
- Check: a fake-podman test for set up and not set up; `stack status --json` is unchanged when not
  set up; existing tests pass.
- Needs: S-1
- Done 2026-12-01: `pytest tests` → 232 passed, 2 skipped (live); `stack status --json` identical before and after.

### [x] S-3: `stack db` manages owners
- Files: `postgres/db.sh`, `stack`, tests
- Interfaces: `stack db add OWNER [--in DATABASE]`, `list`, `show OWNER` (settings, password
  hidden), `rotate OWNER`, `drop OWNER`, `shell [DATABASE]`. Client file `clients/OWNER.env`:
  `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, `PGSCHEMA`, for `podman run
  --env-file`.
- Values: OWNER and DATABASE match `^[a-z][a-z0-9_]{0,47}$`, and can't be `postgres`, `public`,
  `template0`, `template1` or start with `pg_`. Passwords are 32 random bytes, URL-safe. `CONNECT`
  revoked from PUBLIC on every database; `search_path` is the owner's schema, then `public`
  (for `vector`). At most 20 connections per owner. `add` is idempotent. `drop` backs up first,
  then asks for the owner's name.
- Check: two owners in one database, one in another. Each can create a table and a vector column;
  each is refused the others' tables, and the third is refused the shared database.
- Needs: S-2
- Done 2026-12-01: `POSTGRES_LIVE=1 pytest tests/test_postgres_db.py` → 6 passed (owners kept apart, others'
  roles left alone, drop, rotate; no password in the log).

### [x] S-4: Backup and restore
- Files: `postgres/db.sh`, tests
- Interfaces: `stack db backup [DATABASE]` → `$ECO/postgres/backups/DATABASE-YYYYMMDD-HHMMSS.dump`
  (`pg_dump -Fc`); `stack db restore FILE --as NEWDB`.
- Values: written to a temporary name and renamed only after `pg_restore --list` reads it; file 600.
  Restore keeps schemas and owners, and refuses if an owner doesn't exist or NEWDB does.
- Check: back up, drop a table, restore as a new database, compare rows and vector values.
- Needs: S-3
- Done 2026-12-01: same run (restore beside the live database, cut-off file refused, failed dump replaces
  nothing).

### [x] S-5: Dashboard and catalog
- Files: `stack-ui/appcode/ui/dashboard.py`, `stack`, `stack-ui/tests/test_status.py`,
  `stack-ui/tests/test_postgres.py`
- Interfaces: `database` in `_CAPS`, `_CAP_ORDER`, `_NEEDS`, `_ICONS` and `stack`'s `CAPS`. The
  stop confirm names what stops working. `stack frontend remove` says when an owner of the same
  name keeps its data, and how to drop it; it never drops it.
- Check: card present when set up and absent when not (status test); a catalog entry needing
  `database` validates; removing a frontend leaves its owner.
- Needs: S-3
- Done 2026-12-01: `pytest tests` passes. The card has not been seen in a browser yet: S-7 does that.

### [x] S-6: Daily backups
- Files: a systemd service and timer template, `stack`, tests
- Values: 03:30, keep the newest 7 per database, never delete the last good one; skipped with a log
  line when Postgres is down. `stack doctor` warns when the newest backup is over 48 h old.
- Check: run the service by hand twice; the retention test uses fake dates.
- Needs: S-4
- Done 2026-12-01: `pytest tests` → 240 passed; live: nightly run twice with dated files, newest 7 kept, nothing
  else touched, nothing pruned after a failed backup. The systemd timer itself is first run in S-7.

### [x] S-7: Set up on this machine (changes running services: ask first)
- Pulls the image, creates volume, secret and state directory, starts the server. Other backends
  are not restarted; the dashboard is, to take S-5.
- Undo: `stack down postgres`, remove the container, volume and secret, and `$ECO/postgres/`.
- Check: `stack doctor`, `stack db add` of a test owner, a connection from another container on
  `ai-net`, then drop it. `stack off` leaves it up; `stack down backends` stops it cleanly.
- Needs: S-6
- Done 2026-12-01: set up and started; no published port; test owner used pgvector from another container on
  `ai-net`; the backup service ran twice by hand; owner dropped, its login and database gone; the dashboard
  was rebuilt and shows the card (smoke test: 0 console errors); no other container was recreated. **Not run
  here:** `stack off` and `stack down backends` (they stop everyone's text; the user skipped it). Covered by
  `test_off_leaves_postgres_and_down_stops_it` with a fake podman.

### [x] S-8: Docs
- Files: `CLAUDE.md`, `CHANGELOG.md` (a minor release), `docs/wiki/backends.md`,
  `docs/wiki/frontends.md` (how a frontend takes its client file), `docs/wiki/architecture.md`,
  `docs/wiki/troubleshooting.md`
- Check: `docs/publish-wiki.sh --dry-run`; every command shown is run once.
- Needs: S-5
- Done 2026-12-01: commands run on the real database or on scratch names, including recovery after a lost
  volume; `README.md` and `docs/wiki/README.md` too. The release number is for the release PR.

## Likely failures

1. Marker present but volume gone → refuse to start, never create an empty database in its place;
   say how to restore → S-1 test.
2. Killed while writing, or power loss → recovers on start; `up` waits through recovery → S-1 test
   with `podman kill`.
3. A frontend starts before Postgres is ready at boot → backends start before frontends; the wiki
   tells frontends to retry → S-8.
4. Image uid or rootless volume permissions differ on another host → the start says so plainly →
   S-1, run on both host profiles if reachable.
5. Disk full → backups fail without replacing good ones → S-4 test with a failing dump.

## Not doing

Any app's schema, migration or data move · a host port or LAN access · replication, WAL archiving or
point-in-time recovery · major-version upgrades · a SQL console in the dashboard · automatic
provisioning from `frontend.json` (worth revisiting once two frontends use it).

## Decided while building

- **D-16: `stack db` deletes no files but old backups.** A dropped owner's settings move to `dropped/`; a failed
  backup stays as `.partial`, reported by `stack doctor`. The nightly run deletes only files named exactly
  like a database's backups, only after that database's new backup succeeded, never its newest 7. Backups made
  by hand count too. (user)
- **D-17: `drop` keeps a database that holds anyone else's schema,** counting restored copies. (Claude)
- **D-13: Text sorts by the builtin `C.UTF-8` provider.** Indexes can't break when the image's C library
  changes. Cost: plain sorting is by code point, so an app wanting language order names an ICU
  collation; changing the default later means dump and restore. (Claude)
- **D-19: Mimir's container is `postgres-local`** (2026-12-11), like the other backends' `*-local`;
  its alias `postgres` on ai-net is unchanged, so apps are too. `postgres` is a name people give their
  own databases, and with Mimir required (D-18) a clash would stop `stack up` everywhere. Only
  `postgres/start.sh` moves ours, under its lock: `--setup` (`stack install postgres`) renames it while
  it runs (no outage, data untouched), and any start creates it under the new name after stopping the
  old one. Every other command only looks where it is (`postgres/names.sh`), so status, `stack db` and
  backups never wait on or race a move. (user; the name, Claude)
- **D-14: A container named `postgres` that ai-stack didn't create is refused, not replaced.** It is
  a common name, and replacing it could take someone's database down. (Claude)
