#!/usr/bin/env bash
# `stack db`: owners (a login role with its own schema), backups and restores on the shared
# Postgres. Terminal only; the dashboard has none of this. See POSTGRES_PLAN.md.
#
#   stack db add OWNER [--in DATABASE]   login + schema + connection file. DATABASE defaults to a
#                                        new one named OWNER. Safe to repeat.
#   stack db list                        owners, their databases and sizes
#   stack db show OWNER                  connection settings, password hidden
#   stack db rotate OWNER                new password, same file
#   stack db drop OWNER                  back up, ask for the name, delete its data and login
#   stack db shell [DATABASE]            psql as the superuser
#   stack db backup [DATABASE]           one database, or every one of the stack's
#   stack db restore FILE --as NEWDB     into a new database; never over an existing one
#   stack db use OWNER DATABASE          point an owner at another database that holds its schema
#
# Which roles and databases are the stack's is recorded in their Postgres comments ("ai-stack
# owner: DATABASE", "ai-stack database"); others are never touched. The only files ever deleted
# are old backups, by `nightly` (the daily timer): a dropped owner's settings move to dropped/, a
# failed backup stays as .partial (stack doctor).
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ECO="${AI_ECOSYSTEM:-$(dirname "$(dirname "$SCRIPT_DIR")")}"
STATE="${POSTGRES_STATE:-$ECO/postgres}"
. "${SCRIPT_DIR}/names.sh"     # the container's name (D-19)
pg_resolve      # read-only: where ours is (the old name until start.sh moves it)
C="${PG_CONTAINER}"
CLIENTS="${STATE}/clients"
BACKUPS="${STATE}/backups"

die() { echo "db: $*" >&2; exit 1; }
usage() { sed -n '5,14s/^# \{0,3\}//p' "${BASH_SOURCE[0]}" >&2; exit 2; }

name_ok() {   # $1 = what it is, $2 = the name
  [[ $2 =~ ^[a-z][a-z0-9_]{0,47}$ ]] \
    || die "$1 must be lower-case letters, digits and _, starting with a letter (48 at most): '$2'"
  case "$2" in postgres|public|template0|template1|pg_*) die "'$2' is reserved by Postgres" ;; esac
}

# Names pass name_ok before they reach SQL; passwords only ever travel on stdin.
sql() { podman exec -i -u "$PG_UID" "$C" psql -XAtq -v ON_ERROR_STOP=1 -d "${1:-postgres}"; }
ask() { sql "${2:-postgres}" <<<"$1"; }
owner_db() {   # the database an owner of ours lives in; nothing if there is no such owner
  ask "select substr(d.description, 17) from pg_roles r
       join pg_shdescription d on d.objoid = r.oid and d.classoid = 'pg_authid'::regclass
       where r.rolname = '$1' and d.description like 'ai-stack owner: %'"
}
our_dbs() {
  ask "select b.datname from pg_database b
       join pg_shdescription d on d.objoid = b.oid and d.classoid = 'pg_database'::regclass
       where d.description = 'ai-stack database' order by 1"
}
role_exists() { [ -n "$(ask "select 1 from pg_roles where rolname = '$1'")" ]; }
db_exists()   { [ -n "$(ask "select 1 from pg_database where datname = '$1'")" ]; }
db_ours()     { grep -qxF -- "$1" <<<"$(our_dbs)"; }
need_owner()  { name_ok owner "$1"; DB="$(owner_db "$1")"; [ -n "$DB" ] || die "no owner '$1' (stack db list)"; }

set_password() {   # $1 = owner, $2 = database: a new password, in Postgres and in the client file
  local pw f="${CLIENTS}/$1.env"
  pw="$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n')"
  # A statement that fails is otherwise written to the server's log, password and all.
  sql <<<"set log_min_error_statement = panic; alter role \"$1\" login password '$pw';"
  cat >"$f.new" <<EOF
DATABASE_URL=postgresql://$1:$pw@postgres:5432/$2
PGHOST=postgres
PGPORT=5432
PGDATABASE=$2
PGUSER=$1
PGPASSWORD=$pw
PGSCHEMA=$1
EOF
  mv -f "$f.new" "$f"
}

make_db() {   # $1 = a database that does not exist yet
  sql <<EOF
create database "$1";
comment on database "$1" is 'ai-stack database';
revoke all on database "$1" from public;
EOF
}

admit() {   # $1 = owner, $2 = database: may connect, and finds its own schema first
  sql <<EOF
grant connect, temporary on database "$2" to "$1";
alter role "$1" in database "$2" set search_path = "$1", public;
EOF
}

cmd_add() {
  local o="" d="" explicit="" have
  while (($#)); do
    case "$1" in
      --in) [ -n "${2:-}" ] || usage; d=$2; explicit=1; shift 2 ;;
      -*) usage ;;
      *) [ -z "$o" ] || usage; o=$1; shift ;;
    esac
  done
  [ -n "$o" ] || usage
  name_ok owner "$o"; d="${d:-$o}"; name_ok database "$d"
  have="$(owner_db "$o")"
  if [ -n "$have" ]; then
    [[ -z $explicit || $have == "$d" ]] || die "'$o' already lives in database '$have'"
    d=$have
  else
    if role_exists "$o"; then die "a role '$o' exists that stack did not create"; fi
    if db_exists "$d"; then
      db_ours "$d" || die "a database '$d' exists that stack did not create"
      [ -n "$explicit" ] || die "database '$d' already exists — to share it: stack db add $o --in $d"
    fi
  fi
  # The login first, recorded as ours: if anything below is cut short, adding again finishes it.
  sql <<EOF
revoke connect on database postgres, template1 from public;
begin;
select 'create role "$o" nologin nosuperuser nocreatedb nocreaterole connection limit 20'
  where not exists (select 1 from pg_roles where rolname = '$o') \gexec
comment on role "$o" is 'ai-stack owner: $d';
commit;
EOF
  db_exists "$d" || make_db "$d"
  sql "$d" <<EOF
create extension if not exists vector schema public;
revoke create on schema public from public;
create schema if not exists "$o" authorization "$o";
EOF
  admit "$o" "$d"
  if [ -f "${CLIENTS}/$o.env" ]; then echo "'$o' is set up in database '$d'"
  else set_password "$o" "$d"; echo "'$o' can log in to database '$d'"; fi
  echo "  settings, for podman run --env-file: ${CLIENTS}/$o.env"
}

cmd_list() {
  [ $# = 0 ] || usage
  ask "select rpad(r.rolname, 24) || rpad(b.datname, 24) || pg_size_pretty(pg_database_size(b.oid))
       from pg_roles r
       join pg_shdescription d on d.objoid = r.oid and d.classoid = 'pg_authid'::regclass
       join pg_database b on b.datname = substr(d.description, 17)
       where d.description like 'ai-stack owner: %' order by 1"
}

cmd_show() {
  [ $# = 1 ] || usage
  need_owner "$1"
  [ -f "${CLIENTS}/$1.env" ] || die "${CLIENTS}/$1.env is missing — stack db rotate $1 writes a new one"
  sed -E -e 's/^PGPASSWORD=.*/PGPASSWORD=********/' \
         -e 's#^(DATABASE_URL=[^:]+://[^:]+:)[^@]+@#\1********@#' "${CLIENTS}/$1.env"
}

cmd_rotate() {
  [ $# = 1 ] || usage
  need_owner "$1"; set_password "$1" "$DB"
  echo "new password for '$1' in ${CLIENTS}/$1.env — restart what uses it"
}

backup_one() {   # $1 = database; prints the file
  local f
  f="${BACKUPS}/$1-$(date +%Y%m%d-%H%M%S).dump"
  [[ ! -e $f && ! -e $f.partial ]] || { echo "db: $f already exists" >&2; return 1; }
  # Named .dump only once it is complete and reads back.
  if podman exec -u "$PG_UID" "$C" pg_dump -Fc -d "$1" >"$f.partial" \
     && podman exec -i -u "$PG_UID" "$C" pg_restore --list <"$f.partial" >/dev/null; then
    mv "$f.partial" "$f"; echo "$f"
  else
    echo "db: backup of '$1' failed ($f.partial); earlier backups are untouched" >&2; return 1
  fi
}

cmd_backup() {
  [ $# -le 1 ] || usage
  local d rc=0 dbs
  if [ $# = 1 ]; then
    name_ok database "$1"
    db_ours "$1" || die "no database '$1' of the stack's (stack db list)"
    backup_one "$1"; return
  fi
  dbs="$(our_dbs)"
  for d in $dbs; do backup_one "$d" || rc=1; done
  return $rc
}

# What the timer runs. A database is pruned only right after its own new backup succeeded, and
# only of files named exactly like its backups; its newest KEEP stay. Databases that no longer
# exist are never pruned, so the backup `drop` made is kept.
KEEP=7
cmd_nightly() {
  [ $# = 0 ] || usage
  local d dbs rc=0
  dbs="$(our_dbs)"
  for d in $dbs; do
    if backup_one "$d"; then prune "$d" || rc=1; else rc=1; fi
  done
  return $rc
}
prune() {   # $1 = database
  local old
  find "${BACKUPS:?}" -maxdepth 1 -type f -regextype posix-extended \
       -regex ".*/$1-[0-9]{8}-[0-9]{6}\.dump" -printf '%f\n' \
    | sort -r | tail -n +$((KEEP + 1)) \
    | while read -r old; do rm -- "${BACKUPS:?}/${old:?}" && echo "removed old backup $old"; done
}

cmd_use() {   # after a restore: the owner's settings name the other database from now on
  [ $# = 2 ] || usage
  local o=$1 d=$2 f
  need_owner "$o"; name_ok database "$d"
  db_ours "$d" || die "no database '$d' of the stack's (stack db list)"
  [ -n "$(ask "select 1 from pg_namespace n join pg_roles r on r.oid = n.nspowner
               where n.nspname = '$o' and r.rolname = '$o'" "$d")" ] || die "'$o' has no schema in '$d'"
  f="${CLIENTS}/$o.env"
  [ -f "$f" ] || die "$f is missing — stack db rotate $o writes a new one, then try again"
  admit "$o" "$d"
  ask "comment on role \"$o\" is 'ai-stack owner: $d'"
  sed -E -e "s/^PGDATABASE=.*/PGDATABASE=$d/" -e "s#^(DATABASE_URL=.*/)[^/]*\$#\1$d#" "$f" >"$f.new"
  mv -f "$f.new" "$f"
  echo "'$o' uses '$d' from now on ('$DB' is kept) — restart what uses it"
}

cmd_restore() {
  [[ $# = 3 && $2 == --as ]] || usage
  local file=$1 d=$3 toc owners o
  name_ok database "$d"
  [ -f "$file" ] || die "no file $file"
  if db_exists "$d"; then die "database '$d' already exists; restore always makes a new one"; fi
  toc="$(podman exec -i -u "$PG_UID" "$C" pg_restore --list <"$file")" || die "$file is not a readable backup"
  # Entries are "id; oid oid TYPE schema name owner". Ones without an owner (extensions) end in
  # a space; Postgres' own roles are left out.
  owners="$(grep -v -e '^;' -e ' $' <<<"$toc" | awk 'NF {print $NF}' \
            | grep -E '^[a-z][a-z0-9_]*$' | grep -vE '^(postgres$|pg_)' | sort -u || true)"
  for o in $owners; do
    [ -n "$(owner_db "$o")" ] || die "the backup belongs to '$o', which does not exist here — stack db add $o first"
  done
  make_db "$d"
  if ! podman exec -i -u "$PG_UID" "$C" pg_restore --exit-on-error --single-transaction -d "$d" <"$file"; then
    ask "drop database \"$d\""      # the new, empty one made a moment ago
    die "restore failed; '$d' was not kept and nothing else changed"
  fi
  ask "revoke create on schema public from public" "$d"
  for o in $owners; do admit "$o" "$d"; done
  echo "restored into '$d'; the database it came from, if it is still here, is unchanged"
}

cmd_drop() {
  [ $# = 1 ] || usage
  local o=$1 count elsewhere ans f
  need_owner "$o"
  elsewhere="$(ask "select distinct b.datname from pg_shdepend s join pg_database b on b.oid = s.dbid
                    join pg_roles r on r.oid = s.refobjid and s.refclassid = 'pg_authid'::regclass
                    where r.rolname = '$o' and b.datname <> '$DB'" | tr '\n' ' ')"
  [ -z "$elsewhere" ] || die "'$o' also owns data in: ${elsewhere}— drop those databases first (stack db shell)"
  [ -t 0 ] || die "drop asks for confirmation, so it needs a terminal"
  # Anyone else in this database: an owner who lives here, or one whose restored copy is here.
  count="$(ask "select count(*) from pg_shdescription d join pg_roles r on r.oid = d.objoid
                where d.classoid = 'pg_authid'::regclass and d.description = 'ai-stack owner: $DB'
                and r.rolname <> '$o'")"
  if db_exists "$DB"; then
    count=$((count + $(ask "select count(*) from pg_namespace n join pg_roles r on r.oid = n.nspowner
                            where r.rolname not in ('$o', 'postgres') and r.rolname !~ '^pg_'" "$DB")))
    f="$(backup_one "$DB")"; echo "backup: $f"
  fi
  if [ "$count" = 0 ]; then echo "This deletes database '$DB' and the login '$o'."
  else echo "This deletes schema '$o' in '$DB' and the login '$o'; the other owners stay."; fi
  read -r -p "Type $o to go on: " ans
  [ "$ans" = "$o" ] || die "not dropped"
  sql <<EOF
alter role "$o" nologin;
select pg_terminate_backend(pid) from pg_stat_activity where usename = '$o' \g /dev/null
EOF
  if [ "$count" = 0 ]; then ask "drop database if exists \"$DB\""
  else ask "drop owned by \"$o\"" "$DB"; fi      # no cascade: another owner's object stops it
  ask "drop role \"$o\""
  if [ -f "${CLIENTS}/$o.env" ]; then
    mkdir -p "${STATE}/dropped"
    mv "${CLIENTS}/$o.env" "${STATE}/dropped/$o-$(date +%Y%m%d-%H%M%S).env"
  fi
  echo "dropped '$o'"
}

[ $# -ge 1 ] || usage
verb=$1; shift
case "$verb" in add|list|show|rotate|drop|use|shell|backup|restore|nightly) ;; *) usage ;; esac
[ -d "$STATE" ] || die "Postgres is not set up — stack install postgres"
# Only ours (names.sh): never someone else's container that has the name.
if [ -z "${PG_OURS}" ] || ! podman exec "$C" pg_isready -q -h 127.0.0.1 -U postgres 2>/dev/null; then
  # A stopped database is a choice (stack down), not a failed backup.
  if [ "$verb" = nightly ]; then echo "Postgres is not running — backups skipped"; exit 0; fi
  die "Postgres is not running — stack postgres"
fi
# As the image's postgres user, by number: podman on some machines can't resolve any user name in
# `exec -u` ("unable to find user postgres", #98). Asked of the container, since images differ.
PG_UID="$(podman exec "$C" sh -c 'echo "$(id -u postgres):$(id -g postgres)"')" || PG_UID=""
[[ $PG_UID =~ ^[0-9]+:[0-9]+$ ]] || die "couldn't find the postgres user in the container $C"
if [ "$verb" = shell ]; then
  [ $# -le 1 ] || usage
  if [ $# = 1 ]; then name_ok database "$1"; fi
  tty=(); if [ -t 0 ]; then tty=(-t); fi       # piped SQL must end with its input
  exec podman exec -i "${tty[@]}" -u "$PG_UID" "$C" psql -d "${1:-postgres}"
fi
"cmd_$verb" "$@"
