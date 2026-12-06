#!/usr/bin/env bash
# Start My App as a container on ai-net, the Pantheon AI Ecosystem's network. `stack my-app` runs this
# (frontend.json "start"); `stack frontend add|update` runs it with --build-only ("build").
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ECO="$(dirname "$SCRIPT_DIR")"          # the folder the stack and every frontend live in
IMAGE="localhost/my-app:latest"
CONTAINER="my-app"                      # = frontend.json "container"
PORT=7890                               # = frontend.json "port"
APP_DB="my_app"                         # the name you give `stack db add`, if you use the database

BUILD=0 ONLY=0
for a in "$@"; do
  case "$a" in
    --rebuild)    BUILD=1 ;;
    --build-only) BUILD=1 ONLY=1 ;;
    *) echo "usage: $0 [--rebuild|--build-only]"; exit 1 ;;
  esac
done

if ((BUILD)) || ! podman image exists "$IMAGE"; then
  podman build -t "$IMAGE" -f "$SCRIPT_DIR/Containerfile" "$SCRIPT_DIR"
fi
((ONLY)) && exit 0

podman network exists ai-net || { echo "no ai-net network: install Pantheon AI Ecosystem first (stack install)"; exit 1; }
podman rm -f "$CONTAINER" >/dev/null 2>&1 || true
mkdir -p "$SCRIPT_DIR/data"
# The user's own files (what they make, export or open in another program, such as a Godot
# project) go under the user data root, in <root>/my-app/<project>/: the JotunheimPress
# convention. `stack` passes the root and creates it; run by hand, it is ~/jotunheimPress.
# The whole root is mounted, so one app can open what another made. Create my-app/ when you
# first save there, not here. Nothing big (models) goes in it: :z relabels it on every start.
ROOT="${JOTUNHEIM_USER_ROOT:-$HOME/jotunheimPress}"
mkdir -p "$ROOT"

# The shared database is optional: pass its settings only when `stack db add` has written them.
DB_ARGS=()
DB_ENV="$ECO/postgres/clients/$APP_DB.env"
[[ -f $DB_ENV ]] && DB_ARGS=(--env-file "$DB_ENV")

podman run -d \
  --name "$CONTAINER" \
  --restart unless-stopped \
  --network ai-net \
  -p "$PORT:7890" \
  -e ORACLE_URL=http://oracle:5001 \
  -e COMFY_URL=http://comfyui:8188 \
  -e FORTUNA_URL=http://fortuna:8009 \
  "${DB_ARGS[@]}" \
  -v "$SCRIPT_DIR/data:/app/data:Z" \
  -v "$ROOT:/root/jotunheimPress:z" \
  -e JOTUNHEIM_USER_ROOT=/root/jotunheimPress \
  "$IMAGE" >/dev/null

# Return once it answers, so `stack my-app` can report it up.
for _ in $(seq 1 30); do
  curl -sf -m 2 "http://127.0.0.1:$PORT/api/health" >/dev/null && { echo "my-app up at http://localhost:$PORT"; exit 0; }
  sleep 1
done
echo "my-app did not answer on :$PORT: podman logs $CONTAINER"; exit 1
