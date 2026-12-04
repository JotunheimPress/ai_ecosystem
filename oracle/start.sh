#!/usr/bin/env bash
# Oracle, the stack's own text service (TEXT_SERVICE_PLAN.md, oracle/CLAUDE.md): container
# `oracle-local` on ai-net, from a stock python image with server.py mounted read-only. No host
# port: the router reaches it, and its health is read through the router.
#
# Usage:
#   ./start.sh          (re)create it; settings from $ECO/oracle/oracle.env (written by `stack`)
#   ./start.sh --check  exit 0 if the running container was created from the current config,
#                       1 if it is stale or not running. Changes nothing.
#   ./start.sh --setup  first-time setup: create $ECO/oracle/oracle.env (from ORACLE_ROUTE and
#                       ORACLE_KOBOLD_URL in the environment) unless it exists. Starts nothing.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ECO="${AI_ECOSYSTEM:-$(dirname "$(dirname "$SCRIPT_DIR")")}"
STATE="${ORACLE_STATE:-$ECO/oracle}"          # oracle.env lives here, never committed
# python 3.12.16 on alpine, amd64, pinned by digest (pulled 2026-12-04).
IMAGE="docker.io/library/python@sha256:a61cbd76a882645de7f91423329fe43a67eed60d7da24f9e5331414bb3618b20"
CONTAINER_NAME="${ORACLE_CONTAINER:-oracle-local}"
NET="${ORACLE_NET:-ai-net}"

if [ "${1:-}" = --setup ]; then
    mkdir -p "${STATE}"
    if [ -f "${STATE}/oracle.env" ]; then
        echo "Oracle settings already in ${STATE}/oracle.env"
    else
        route="${ORACLE_ROUTE:-local}"; url="${ORACLE_KOBOLD_URL:-http://koboldcpp-local:5001}"
        # Only the forms `stack` writes: never free-form text into a file Oracle parses.
        [[ "${route}" =~ ^(local|halo)$ ]] || { echo "bad ORACLE_ROUTE: ${route}" >&2; exit 1; }
        [[ "${url}" =~ ^http://[A-Za-z0-9.-]+:[0-9]+$ ]] || { echo "bad ORACLE_KOBOLD_URL: ${url}" >&2; exit 1; }
        printf '# Written by stack (stack route). Parsed, never sourced, by oracle/server.py.\nORACLE_ROUTE=%s\nORACLE_KOBOLD_URL=%s\n' \
            "${route}" "${url}" > "${STATE}/oracle.env.tmp"
        mv "${STATE}/oracle.env.tmp" "${STATE}/oracle.env"
        echo "Oracle settings written to ${STATE}/oracle.env (route ${route})"
    fi
    exit 0
fi

SERVER="${SCRIPT_DIR}/server.py"
# Everything the container is created from, except its name and its config label. server.py is
# in the hash because it is mounted, not baked: a changed file needs a new process. oracle.env is
# not: `stack route` changes it and Oracle reloads it live (POST /oracle/v1/reload).
RUN_ARGS=(
    --restart=on-failure:5
    --network "${NET}"
    -e ORACLE_ENV_FILE=/etc/oracle/oracle.env
    -e ORACLE_PORT=5001
    -e PYTHONUNBUFFERED=1
    -v "${SERVER}:/opt/oracle/server.py:ro,z"
    # The directory, not the file: `stack` replaces oracle.env by rename, which a file mount
    # would never see.
    -v "${STATE}:/etc/oracle:ro,z"
    --health-cmd "python3 -c 'import urllib.request as u; u.urlopen(\"http://127.0.0.1:5001/health\", timeout=3)'"
    --health-interval 30s --health-timeout 5s --health-start-period 5s --health-retries 3
    "${IMAGE}" python3 /opt/oracle/server.py
)
CONFIG_HASH="$({ printf '%s\n' "${RUN_ARGS[@]}"; cat "${SERVER}"; } | sha256sum | cut -c1-16)"

if [ "${1:-}" = --check ]; then
    have="$(podman inspect -f '{{.State.Status}} {{index .Config.Labels "ai-stack.config"}}' "${CONTAINER_NAME}" 2>/dev/null || true)"
    [ "${have}" = "running ${CONFIG_HASH}" ] && exit 0
    exit 1
fi

[ -f "${STATE}/oracle.env" ] || { echo "Oracle is not set up (no ${STATE}/oracle.env) — stack install oracle" >&2; exit 1; }
podman image exists "${IMAGE}" || { echo "Oracle's image is missing — stack install oracle" >&2; exit 1; }
podman network exists "${NET}" 2>/dev/null || podman network create "${NET}" >/dev/null

if podman container exists "${CONTAINER_NAME}" 2>/dev/null; then
    podman rm -f "${CONTAINER_NAME}" >/dev/null
fi
echo "Starting Oracle ($(grep -oP '^ORACLE_ROUTE=\K.*' "${STATE}/oracle.env" || echo local) → $(grep -oP '^ORACLE_KOBOLD_URL=\K.*' "${STATE}/oracle.env" || echo '?'))"
podman run -d --name "${CONTAINER_NAME}" --label "ai-stack.config=${CONFIG_HASH}" "${RUN_ARGS[@]}" >/dev/null

for _ in $(seq 1 20); do
    podman exec "${CONTAINER_NAME}" python3 -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:5001/health", timeout=2)' \
        >/dev/null 2>&1 && { echo "==> Oracle up. Logs: podman logs -f ${CONTAINER_NAME}"; exit 0; }
    sleep 0.5
done
echo "Oracle did not answer. Logs:" >&2
podman logs --tail 15 "${CONTAINER_NAME}" 2>&1 | sed 's/^/    /' >&2
exit 1
