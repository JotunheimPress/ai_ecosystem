# Mimir's container name, sourced by `stack`, start.sh and db.sh (D-19).
#
# The container is `postgres-local`, like the other backends' `*-local`; apps reach it as
# `postgres:5432` through its network alias, which hasn't changed. Until 2026-12 it was named
# `postgres`, a name people give their own databases. A container of ours under that name is
# renamed once, while running (podman keeps its health check, restart policy and alias), and
# `$STATE/renamed` records that it was looked at, so later calls cost one stat.
#
# Only for the real names: with POSTGRES_CONTAINER set (tests, scratch names) nothing is renamed
# unless POSTGRES_LEGACY_CONTAINER names the old one too, so a test can never take the real one.

PG_CONTAINER="${POSTGRES_CONTAINER:-postgres-local}"
if [[ -n ${POSTGRES_LEGACY_CONTAINER:-} ]]; then
  PG_LEGACY_CONTAINER=$POSTGRES_LEGACY_CONTAINER
elif [[ -z ${POSTGRES_CONTAINER:-} ]]; then
  PG_LEGACY_CONTAINER=postgres
else
  PG_LEGACY_CONTAINER=""
fi

pg_label() {   # $1 = container: prints its ai-stack config label (empty: not ours); fails if podman does
  podman inspect -f '{{index .Config.Labels "ai-stack.config"}}' "$1" 2>/dev/null
}

pg_ours() {   # $1 = container: created by ai-stack (its config label), not someone else's
  [[ -n "$(pg_label "$1")" ]]
}

pg_container_exists() {   # sets PG_EXISTS to yes, no or unknown; returns 0, so safe under set -e
  local rc=0
  podman container exists "$1" 2>/dev/null || rc=$?
  case $rc in 0) PG_EXISTS=yes ;; 1) PG_EXISTS=no ;; *) PG_EXISTS=unknown ;; esac
}

# One command at a time renames or starts Mimir (`$STATE/.lock`), or two racing commands could
# each decide where it is and start a second server on the same data. pg_lock takes it and keeps
# it until the process ends (start.sh); PG_LOCKED says this process holds it, since a second
# flock from the same process would wait on itself. A process that outlives the holder (podman
# run -d's monitor) must be started without the lock's file: `{PG_LOCK_FD}>&-`. Returns 1 if it isn't free within $2 seconds.
PG_LOCKED=""
pg_lock() {   # $1 = state directory, $2 = seconds to wait
  [[ -n $PG_LOCKED ]] && return 0
  exec {PG_LOCK_FD}>>"$1/.lock" || return 1
  if flock -w "$2" "$PG_LOCK_FD"; then PG_LOCKED=1; return 0; fi
  exec {PG_LOCK_FD}>&-
  return 1
}
pg_unlock() { [[ -n $PG_LOCKED ]] || return 0; exec {PG_LOCK_FD}>&-; PG_LOCKED=""; }

# pg_rename_legacy STATE: move our container from the old name to the new one, once, under the
# lock. Where it ends up, PG_CONTAINER names it: the new name once moved; the old name while it
# can't be moved (the new name is someone else's, the rename failed, podman couldn't say, the
# lock was busy), so every command keeps finding the running database, and it is tried again next
# time. `$STATE/renamed` is written only once nothing is left under the old name.
# Safe under set -e: it always returns 0.
pg_rename_legacy() {
  local state=$1 old=$PG_LEGACY_CONTAINER held=$PG_LOCKED
  [[ -n $old && $old != "$PG_CONTAINER" && -d $state && ! -e $state/renamed ]] || return 0
  pg_lock "$state" "${POSTGRES_LOCK_WAIT:-10}" || { PG_CONTAINER=$old; return 0; }
  _pg_rename "$state" "$old"
  [[ -n $held ]] || pg_unlock     # start.sh keeps the lock it took itself
  return 0
}

_pg_rename() {   # under the lock: $1 state, $2 old name
  local state=$1 old=$2 label new_label
  [[ -e $state/renamed ]] && return 0                  # another command finished it meanwhile
  pg_container_exists "$old"
  case $PG_EXISTS in
    no) : > "$state/renamed" 2>/dev/null || true; return 0 ;;
    unknown) PG_CONTAINER=$old; return 0 ;;
  esac
  label="$(pg_label "$old")" || { PG_CONTAINER=$old; return 0; }
  if [[ -z $label ]]; then                             # someone else's `postgres`: never ours to move
    : > "$state/renamed" 2>/dev/null || true; return 0
  fi
  pg_container_exists "$PG_CONTAINER"
  case $PG_EXISTS in
    unknown) PG_CONTAINER=$old; return 0 ;;
    no)
      if podman rename "$old" "$PG_CONTAINER" >/dev/null 2>&1; then
        echo "Mimir's container is now ${PG_CONTAINER} (was ${old}); apps still reach it as postgres:5432" >&2
        : > "$state/renamed" 2>/dev/null || true
      else
        PG_CONTAINER=$old                                # tried again next time
      fi
      return 0 ;;
  esac
  # Both names exist. Ours under the new name too (an interrupted move): the new one is Mimir, and
  # start.sh stops the old one before it starts anything, so two never share the volume.
  new_label="$(pg_label "$PG_CONTAINER")" || { PG_CONTAINER=$old; return 0; }
  [[ -n $new_label ]] && return 0
  echo "Mimir stays ${old}: a container named ${PG_CONTAINER} that ai-stack did not create is in" \
    "the way (rename it, then run any stack command)" >&2
  PG_CONTAINER=$old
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
