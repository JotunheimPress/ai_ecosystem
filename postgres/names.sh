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

# pg_rename_legacy STATE: move our container from the old name to the new one, once. If it can't
# be moved (the new name is someone else's, the rename failed, podman couldn't say), PG_CONTAINER
# becomes the old name, so every command keeps finding the running database where it is, and it
# is tried again next time: `$STATE/renamed` is written only once there is nothing left to move.
# Safe under set -e: it always returns 0.
pg_rename_legacy() {
  local state=$1 old=$PG_LEGACY_CONTAINER label
  [[ -n $old && $old != "$PG_CONTAINER" && -d $state && ! -e $state/renamed ]] || return 0
  pg_container_exists "$old"
  case $PG_EXISTS in
    no) : > "$state/renamed" 2>/dev/null || true; return 0 ;;
    unknown) PG_CONTAINER=$old; return 0 ;;
  esac
  if ! label="$(pg_label "$old")"; then PG_CONTAINER=$old; return 0; fi
  if [[ -z $label ]]; then                      # someone else's `postgres`: never ours to move
    : > "$state/renamed" 2>/dev/null || true; return 0
  fi
  pg_container_exists "$PG_CONTAINER"
  if [[ $PG_EXISTS == no ]] && podman rename "$old" "$PG_CONTAINER" >/dev/null 2>&1; then
    echo "Mimir's container is now ${PG_CONTAINER} (was ${old}); apps still reach it as postgres:5432" >&2
    : > "$state/renamed" 2>/dev/null || true
    return 0
  fi
  [[ $PG_EXISTS == yes ]] && echo "Mimir stays ${old}: a container named ${PG_CONTAINER} that ai-stack" \
    "did not create is in the way (rename it, then run any stack command)" >&2
  PG_CONTAINER=$old
  return 0
}
