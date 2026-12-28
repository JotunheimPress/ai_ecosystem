# Mimir's container name, sourced by `stack`, start.sh and db.sh (D-19).
#
# The container is `postgres-local`, like the other backends' `*-local`; apps reach it as
# `postgres:5432` through its network alias, which hasn't changed. Until 2026-12 it was named
# `postgres`, a name people give their own databases.
#
# Everyday commands (status, `stack db`, backups, doctor) only look: pg_resolve finds where ours
# is, and moves nothing. Only start.sh moves it, under its lock: `--setup`
# (`stack install postgres`) renames it while it runs, with no outage, and any start creates it
# under the new name after stopping the old one.
#
# Only for the real names: with POSTGRES_CONTAINER set (tests, scratch names) there is no old
# name unless POSTGRES_LEGACY_CONTAINER gives one too, so a test can never take the real one.

PG_NEW_CONTAINER="${POSTGRES_CONTAINER:-postgres-local}"
if [[ -n ${POSTGRES_LEGACY_CONTAINER:-} ]]; then
  PG_LEGACY_CONTAINER=$POSTGRES_LEGACY_CONTAINER
elif [[ -z ${POSTGRES_CONTAINER:-} ]]; then
  PG_LEGACY_CONTAINER=postgres
else
  PG_LEGACY_CONTAINER=""
fi
[[ $PG_LEGACY_CONTAINER != "$PG_NEW_CONTAINER" ]] || PG_LEGACY_CONTAINER=""
PG_CONTAINER=$PG_NEW_CONTAINER

pg_label() {   # $1 = container: prints its ai-stack config label (empty: not ours); fails if podman does
  podman inspect -f '{{index .Config.Labels "ai-stack.config"}}' "$1" 2>/dev/null
}

pg_ours() {   # $1 = container: created by ai-stack (its config label), not someone else's
  [[ -n "$(pg_label "$1")" ]]
}

# pg_where: what is under each name. Sets PG_NEW and PG_OLD to ours,
# foreign (someone else's: no ai-stack label), none, or unknown (podman didn't answer).
# Returns 0, so it is safe under set -e.
pg_where() {
  # Names first, then each one's label with pg_label (podman inspect): podman 6 turned the
  # `podman ps` template's .Labels into a key=value slice, where `index .Labels "…"` fails
  # (rc 125), which read as "podman did not answer" and stopped every start cold.
  local out name label kind filters=(--filter "name=^${PG_NEW_CONTAINER}\$")
  PG_NEW=none PG_OLD=none
  [[ -n $PG_LEGACY_CONTAINER ]] && filters+=(--filter "name=^${PG_LEGACY_CONTAINER}\$")
  if ! out="$(podman ps -a "${filters[@]}" --format '{{.Names}}' 2>/dev/null)"; then
    PG_NEW=unknown
    [[ -z $PG_LEGACY_CONTAINER ]] || PG_OLD=unknown
    return 0
  fi
  while IFS= read -r name; do
    [[ -n $name ]] || continue
    # No answer is not "someone else's": start.sh would leave ours running and start a second
    # server on its data. So a failed inspect leaves both unknown, as a failed ps does.
    if ! label="$(pg_label "$name")"; then
      PG_NEW=unknown
      [[ -z $PG_LEGACY_CONTAINER ]] || PG_OLD=unknown
      return 0
    fi
    [[ -n $label && $label != "<no value>" ]] && kind=ours || kind=foreign
    if [[ $name == "$PG_NEW_CONTAINER" ]]; then PG_NEW=$kind
    elif [[ -n $PG_LEGACY_CONTAINER && $name == "$PG_LEGACY_CONTAINER" ]]; then PG_OLD=$kind
    fi
  done <<<"$out"
  return 0
}

# pg_resolve: PG_CONTAINER = where ours is. The new name if ours is there; else the old name if
# ours is there (not moved yet); else the new name. PG_OURS is 1 only when a container of ours is
# there: anything that runs commands in it (db.sh, is_up) checks it first, so someone else's
# container under the new name is never used as Mimir. Read-only, no lock; returns 0.
pg_resolve() {
  pg_where
  PG_OURS=""
  if [[ $PG_NEW == ours ]]; then PG_CONTAINER=$PG_NEW_CONTAINER; PG_OURS=1
  elif [[ $PG_OLD == ours ]]; then PG_CONTAINER=$PG_LEGACY_CONTAINER; PG_OURS=1
  else PG_CONTAINER=$PG_NEW_CONTAINER
  fi
  return 0
}

# One command at a time moves, starts or stops Mimir (`$STATE/.lock`), or two racing commands could
# each decide where it is and start a second server on the same data. Held until the process that
# took it ends. Every podman call gets the lock's file closed (the function below): podman may
# leave processes behind (podman run -d's monitor, the rootless pause process started by the first
# call after login), and one that inherited the file would hold the lock for as long as it lives.
# Returns 1 if the lock isn't free within $2 seconds.
podman() {
  if [[ -n ${PG_LOCK_FD:-} ]]; then command podman "$@" {PG_LOCK_FD}>&-; else command podman "$@"; fi
}
pg_lock() {   # $1 = state directory, $2 = seconds to wait
  exec {PG_LOCK_FD}>>"$1/.lock" || return 1
  flock -w "$2" "$PG_LOCK_FD" && return 0
  exec {PG_LOCK_FD}>&-
  unset PG_LOCK_FD
  return 1
}

# pg_alias_clash NET: a container named `postgres` that isn't ours is on NET, where that name is
# Mimir's alias, so apps asking for postgres:5432 may reach it instead. Prints a warning, returns 0.
pg_alias_clash() {
  [[ $PG_CONTAINER != postgres ]] || return 1
  podman container exists postgres 2>/dev/null || return 1
  ! pg_ours postgres || return 1
  podman inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' postgres 2>/dev/null \
    | tr ' ' '\n' | grep -qxF "$1" || return 1
  echo "a container named postgres that isn't Mimir is on $1: apps asking for postgres:5432 may reach it — take it off $1"
}
