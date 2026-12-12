#!/usr/bin/env bash
# Postgres — the shared database for frontends and services on ai-net: PostgreSQL 18 with
# pgvector. Reached as `postgres:5432` on ai-net only: no host port, and not through the router
# (which is HTTP). Logins, schemas and backups: `stack db` (POSTGRES_PLAN.md).
#
# Usage:
#   ./start.sh --setup  first-time setup: pull the image, create the volume, the superuser secret
#                       and the state directory. Idempotent; starts nothing.
#   ./start.sh          (re)create the container and wait until it accepts connections. Refuses
#                       when not set up, and when the data that was there is gone.
#   ./start.sh --check  one read-only line (stack doctor); exit 0 only when the running container
#                       was created from the current config.
#
# State: $ECO/postgres/ (its existence means "set up"). The data is the named volume
# `ai-stack-postgres`. Every name can be overridden, so tests never touch the real ones.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# ai-stack/postgres -> ai-stack -> the ecosystem root (projects are siblings).
ECO="${AI_ECOSYSTEM:-$(dirname "$(dirname "$SCRIPT_DIR")")}"
STATE="${POSTGRES_STATE:-$ECO/postgres}"
# The container's name, and where ours is now: postgres-local, or postgres until moved (names.sh,
# D-19).
. "${SCRIPT_DIR}/names.sh"
# Starting and setting up (which moves it) are one command at a time, held to the end, so no other
# command can move or start Mimir meanwhile; --check only reads.
LOCKED=""
if [[ ${1:-} != --check && -d ${STATE} ]]; then
  if ! pg_lock "${STATE}" "${POSTGRES_LOCK_WAIT:-300}"; then
    echo "Postgres: another stack command has been starting it for 5 minutes; try again" >&2; exit 1
  fi
  LOCKED=1
fi
pg_resolve      # PG_NEW and PG_OLD: ours, foreign, none or unknown; PG_CONTAINER: where ours is
CONTAINER_NAME="${PG_CONTAINER}"
OLD="${PG_LEGACY_CONTAINER}"
VOLUME="${POSTGRES_VOLUME:-ai-stack-postgres}"
SECRET="${POSTGRES_SECRET:-ai-stack-postgres}"
NET="${POSTGRES_NET:-ai-net}"
# pgvector/pgvector:0.8.7-pg18-bookworm, by digest. A new major version can't read this data:
# dump, restore, and then change it.
IMAGE="docker.io/pgvector/pgvector@sha256:38681dc6eaf55308e2a4c6de392d131652dcfac70e1263e35cd9b5ea3fe39782"
# PostgreSQL 18 images keep the data in 18/docker under this, not in the old .../data.
MOUNT=/var/lib/postgresql
PG_VERSION_FILE=18/docker/PG_VERSION
# Written once the server has run: from then on an empty volume is lost data, not a fresh one.
INITIALIZED="${STATE}/initialized"
STOP_TIMEOUT=60

RUN_ARGS=(
    --restart=on-failure:5
    --network "${NET}"
    --network-alias postgres
    --stop-timeout "${STOP_TIMEOUT}"
    --shm-size 256m
    -v "${VOLUME}:${MOUNT}"
    # Readable by the image's postgres user (uid 999) only; never in argv or the environment.
    --secret "${SECRET},type=mount,target=postgres-superuser,uid=999,gid=999,mode=0400"
    -e POSTGRES_PASSWORD_FILE=/run/secrets/postgres-superuser
    # The builtin provider sorts the same whatever C library the image carries, so an image
    # update can't silently break text indexes.
    -e "POSTGRES_INITDB_ARGS=--encoding=UTF8 --locale-provider=builtin --builtin-locale=C.UTF-8"
    # TCP, not the socket: during first-run setup the image's server listens only on a socket.
    --health-cmd "pg_isready -q -h 127.0.0.1 -U postgres"
    --health-interval 30s --health-timeout 5s --health-start-period 60s --health-retries 3
    "${IMAGE}"
)
CONFIG_HASH="$(printf '%s\n' "${RUN_ARGS[@]}" | sha256sum | cut -c1-16)"

IN_THE_WAY="a container named ${PG_NEW_CONTAINER} that ai-stack did not create is in the way"

MODE=run
case "${1:-}" in
  --setup) MODE=setup ;;
  --check) MODE=check ;;
  "") ;;
  *) echo "usage: start.sh [--setup | --check]" >&2; exit 2 ;;
esac

label()  { podman inspect -f '{{index .Config.Labels "ai-stack.config"}}' "${CONTAINER_NAME}" 2>/dev/null || true; }
status() { podman inspect -f '{{.State.Status}}' "${CONTAINER_NAME}" 2>/dev/null || true; }

volume_lost() {
  echo "Postgres: ${STATE} says it was set up, but the volume '${VOLUME}' is $1." >&2
  echo "Not starting: that would put an empty database where your data was." >&2
  echo "Backups, if any, are in ${STATE}/backups/. If there is no data to keep, move ${STATE}" >&2
  echo "away and run: stack install postgres" >&2
  exit 1
}

if [[ $MODE == check ]]; then
  if [ ! -d "${STATE}" ]; then echo "Postgres not set up — stack install postgres"; exit 1; fi
  if ! podman volume exists "${VOLUME}"; then echo "Postgres volume ${VOLUME} is missing — its data is gone or was renamed"; exit 1; fi
  if ! podman secret inspect "${SECRET}" >/dev/null 2>&1; then echo "Postgres secret ${SECRET} is missing — stack install postgres"; exit 1; fi
  if ! podman image exists "${IMAGE}"; then echo "Postgres image missing — stack install postgres"; exit 1; fi
  if [[ $PG_NEW == ours && $PG_OLD == ours ]]; then echo "Mimir's old container ${OLD} is still there beside ${PG_NEW_CONTAINER} — stack restart postgres"; exit 1; fi
  if [[ $PG_NEW == foreign ]]; then
    [[ $PG_OLD == ours ]] && { echo "Mimir stays ${OLD}: ${IN_THE_WAY} — rename it, then stack install postgres"; exit 1; }
    echo "Postgres: ${IN_THE_WAY} — rename it (podman rename ${PG_NEW_CONTAINER} NEWNAME)"; exit 1
  fi
  if clash="$(pg_alias_clash "${NET}")"; then echo "Postgres: ${clash}"; exit 1; fi
  case "$(status) $(label)" in
    "running ${CONFIG_HASH}") msg="Postgres running, current config"; rc=0 ;;
    running\ *) msg="Postgres runs an older config — stack restart postgres"; rc=1 ;;
    *) msg="Postgres set up, not running — stack postgres"; rc=1 ;;
  esac
  # Not moved yet: it works as it is, and a rename moves it without a restart.
  if [[ -n ${OLD} && ${CONTAINER_NAME} == "${OLD}" ]]; then
    msg+="; it is still named ${OLD} — stack install postgres renames it ${PG_NEW_CONTAINER} without a restart"; rc=1
  fi
  echo "${msg}"; exit "${rc}"
fi

if [[ $MODE == setup ]]; then
  if [ -d "${STATE}" ] && ! podman volume exists "${VOLUME}"; then volume_lost missing; fi
  podman image exists "${IMAGE}" || { echo "pulling ${IMAGE} …"; podman pull -q "${IMAGE}" >/dev/null; }
  podman volume exists "${VOLUME}" || podman volume create "${VOLUME}" >/dev/null
  if ! podman secret inspect "${SECRET}" >/dev/null 2>&1; then
    # Only used to initialise a new volume; people and tools get in through the socket
    # (podman exec), so a new secret beside an old volume is harmless.
    head -c 32 /dev/urandom | base64 | tr -d '\n=' | podman secret create "${SECRET}" - >/dev/null
  fi
  # Last, so an interrupted setup reads as "not set up" rather than as lost data.
  (umask 077; mkdir -p "${STATE}/clients" "${STATE}/backups")
  chmod 700 "${STATE}" "${STATE}/clients" "${STATE}/backups"
  echo "==> Postgres set up (volume ${VOLUME}, state ${STATE})"
  # The move from the old name, under the lock (taken only when it was set up already: before
  # that there is nothing of ours to move). A rename keeps it running, with its health check,
  # restart policy and alias; if it can't happen, it moves at its next start instead.
  if [[ -n $LOCKED && $PG_OLD == ours ]]; then
    case $PG_NEW in
      none)
        if podman rename "${OLD}" "${PG_NEW_CONTAINER}" >/dev/null 2>&1; then
          echo "==> Mimir's container is now ${PG_NEW_CONTAINER} (was ${OLD}); apps still reach it as postgres:5432"
        else
          echo "Mimir stays ${OLD} for now: podman could not rename it; its next start moves it" >&2
        fi ;;
      ours) echo "Mimir's old container ${OLD} is still there beside ${PG_NEW_CONTAINER}; its next start removes it" >&2 ;;
      foreign) echo "Mimir stays ${OLD}: ${IN_THE_WAY} (rename it, then run this again)" >&2 ;;
    esac
  fi
  exit 0
fi

[ -d "${STATE}" ] || { echo "Postgres is not set up — run: stack install postgres" >&2; exit 1; }
podman volume exists "${VOLUME}" || volume_lost missing
podman secret inspect "${SECRET}" >/dev/null 2>&1 \
  || { echo "Postgres secret ${SECRET} is missing — run: stack install postgres" >&2; exit 1; }
podman image exists "${IMAGE}" \
  || { echo "Postgres image missing — run: stack install postgres" >&2; exit 1; }
[[ $PG_NEW != unknown ]] || { echo "Postgres: podman did not answer; nothing was changed" >&2; exit 1; }

# It starts as the new name, unless someone else's container holds that name and ours is still
# under the old one: then it stays there, rather than refusing to start.
CONTAINER_NAME="${PG_NEW_CONTAINER}"
if [[ $PG_NEW == foreign && $PG_OLD == ours ]]; then
  echo "Mimir stays ${OLD}: ${IN_THE_WAY} (rename it, then stack restart postgres)" >&2
  CONTAINER_NAME="${OLD}"
fi

# Only ever replace ours: anything else under this name is someone else's. Checked before anything
# is stopped, so a refusal leaves the running database alone.
if podman container exists "${CONTAINER_NAME}" && [ -z "$(label)" ]; then
  echo "A container named '${CONTAINER_NAME}' exists that ai-stack did not create; it was left alone." >&2
  echo "Rename it (podman rename ${CONTAINER_NAME} NEWNAME), then try again." >&2
  exit 1
fi
# Never two servers on one volume: our old container goes first.
if [[ $PG_OLD == ours && ${CONTAINER_NAME} != "${OLD}" ]]; then
  echo "Replacing Mimir's old container ${OLD} with ${CONTAINER_NAME}"
  podman stop -t "${STOP_TIMEOUT}" "${OLD}" >/dev/null 2>&1 || true
  podman rm -f "${OLD}" >/dev/null
fi

if podman container exists "${CONTAINER_NAME}"; then
  # Stopped first, with time to finish: `rm -f` alone could kill it mid-write.
  podman stop -t "${STOP_TIMEOUT}" "${CONTAINER_NAME}" >/dev/null 2>&1 || true
  podman rm -f "${CONTAINER_NAME}" >/dev/null
fi

if [ -e "${INITIALIZED}" ] && ! podman run --rm --network none --entrypoint test \
     -v "${VOLUME}:${MOUNT}" "${IMAGE}" -s "${MOUNT}/${PG_VERSION_FILE}"; then
  volume_lost "empty or unreadable"
fi

podman network exists "${NET}" || podman network create "${NET}" >/dev/null
echo "Starting Postgres as ${CONTAINER_NAME} — postgres:5432 on ${NET}"
# Without the lock's file: podman's monitor (conmon) outlives this script, and an inherited lock
# would be held for as long as the container runs.
podman run -d --name "${CONTAINER_NAME}" --label "ai-stack.config=${CONFIG_HASH}" \
    "${RUN_ARGS[@]}" >/dev/null {PG_LOCK_FD}>&-

# Up to two minutes: after a crash it replays its log before it accepts connections.
for _ in $(seq 1 120); do
  if podman exec "${CONTAINER_NAME}" pg_isready -q -h 127.0.0.1 -U postgres 2>/dev/null; then
    : > "${INITIALIZED}"
    if clash="$(pg_alias_clash "${NET}")"; then echo "Warning: ${clash}" >&2; fi
    echo "==> Postgres up. Logs: podman logs -f ${CONTAINER_NAME}"; exit 0
  fi
  [ "$(status)" = exited ] && break
  sleep 1
done
echo "Postgres did not come up (${CONTAINER_NAME}). Logs:" >&2
podman logs --tail 20 "${CONTAINER_NAME}" 2>&1 | sed 's/^/    /' >&2
exit 1
