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
        # The Phase B settings (TEXT_SERVICE_PLAN.md D-9), each validated: a model id has no
        # shell characters, the privacy knob is deny|allow, the context a number. A provider
        # name is never a setting here (D-39), so no URL is accepted.
        extra=""
        for var in ORACLE_OPENROUTER_MODEL ORACLE_OPENROUTER_FALLBACK; do
            val="${!var:-}"
            [ -n "${val}" ] || continue
            [[ "${val}" =~ ^[A-Za-z0-9._/-]+$ ]] || { echo "bad ${var}: ${val}" >&2; exit 1; }
            extra+="${var}=${val}"$'\n'
        done
        data="${ORACLE_OPENROUTER_DATA:-deny}"
        # No ORACLE_MAX_CONTEXT by default (a hosted engine serves the model's own context;
        # the ceiling is opt-in). When provided, it must be a number.
        mc="${ORACLE_MAX_CONTEXT:-}"
        [ -n "${mc}" ] && { [[ "${mc}" =~ ^[0-9]+$ ]] || { echo "bad ORACLE_MAX_CONTEXT: ${mc}" >&2; exit 1; }; }
        [[ "${data}" =~ ^(deny|allow)$ ]] || { echo "bad ORACLE_OPENROUTER_DATA: ${data}" >&2; exit 1; }
        printf '# Written by stack (stack route). Parsed, never sourced, by oracle/server.py.\nORACLE_ROUTE=%s\nORACLE_KOBOLD_URL=%s\n%sORACLE_OPENROUTER_DATA=%s\n%s' \
            "${route}" "${url}" "$([ -n "${mc}" ] && printf 'ORACLE_MAX_CONTEXT=%s\n' "${mc}")" "${data}" "${extra}" > "${STATE}/oracle.env.tmp"
        mv "${STATE}/oracle.env.tmp" "${STATE}/oracle.env"
        echo "Oracle settings written to ${STATE}/oracle.env (route ${route})"
    fi
    exit 0
fi

SERVER="${SCRIPT_DIR}/server.py"
# Everything the container is created from, except its name and its config label. server.py is
# in the hash because it is mounted, not baked: a changed file needs a new process. oracle.env is
# not: `stack route` changes it and Oracle reloads it live (POST /oracle/v1/reload).
# Every provider key that exists is mounted, mode 0400, at /run/secrets/<provider>-key (D-8):
# whatever `stack oracle key <provider>` has put in. A key added or removed changes the config,
# so the next `stack up` (or `stack oracle key` itself) recreates the container around it.
if secret_names="$(podman secret ls --format '{{.Name}}' 2>/dev/null)"; then
    for secret in $secret_names; do
        [[ "${secret}" =~ ^oracle-([a-z0-9]+)-key$ ]] || continue
        EXTRA_ARGS+=(--secret "${secret},type=mount,target=/run/secrets/${secret#oracle-},mode=0400")
    done
fi
# A provider's web address is never a setting (D-39): the tests' override comes from the
# process environment, and is passed through to Oracle the same way.
for var in $(compgen -A variable | grep -E '^ORACLE_[A-Z0-9]+_URL$' || true); do
    val="${!var:-}"
    [ -n "${val}" ] && EXTRA_ARGS+=(-e "${var}=${val}")
done

# Provider keys and the tests' URL override go last but BEFORE the image: appended after the
# command they would be arguments to server.py, not options to podman.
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
    "${EXTRA_ARGS[@]}"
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
route_line="$(grep -oP '^ORACLE_ROUTE=\K.*' "${STATE}/oracle.env" || echo local)"
echo "Starting Oracle (route ${route_line} → $(grep -oP '^ORACLE_KOBOLD_URL=\K.*' "${STATE}/oracle.env" || echo '?'))"
podman run -d --name "${CONTAINER_NAME}" --label "ai-stack.config=${CONFIG_HASH}" "${RUN_ARGS[@]}" >/dev/null

for _ in $(seq 1 20); do
    podman exec "${CONTAINER_NAME}" python3 -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:5001/health", timeout=2)' \
        >/dev/null 2>&1 && { echo "==> Oracle up. Logs: podman logs -f ${CONTAINER_NAME}"; exit 0; }
    sleep 0.5
done
echo "Oracle did not answer. Logs:" >&2
podman logs --tail 15 "${CONTAINER_NAME}" 2>&1 | sed 's/^/    /' >&2
exit 1
