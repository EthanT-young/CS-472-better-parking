#!/usr/bin/env bash
# Quick "deploy a live view" wrapper. Lives in ml/scripts/ next to pi_upload_to_server.py.
# Starts the Pi upload client in the foreground against the given backend.
#
#   ./deploy_live.sh                                   # localhost:8001, 15s
#   SERVER=http://192.168.1.50:8001 ./deploy_live.sh
#   SERVER=... CAMERA_ID=cam1 INTERVAL=10 ./deploy_live.sh
#
# Env vars: SERVER (default http://127.0.0.1:8001), CAMERA_ID, INTERVAL (default 15),
#           SOURCE (default 0), CONF (default 0.5)
set -euo pipefail

SERVER="${SERVER:-http://127.0.0.1:8001}"
INTERVAL="${INTERVAL:-15}"
SOURCE="${SOURCE:-0}"
CONF="${CONF:-0.5}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ARGS=(--url "$SERVER" --interval "$INTERVAL" --source "$SOURCE" --conf "$CONF")
if [[ -n "${CAMERA_ID:-}" ]]; then
  ARGS+=(--camera-id "$CAMERA_ID")
fi

echo "Checking backend at $SERVER ..."
if ! python3 "$SCRIPT_DIR/pi_upload_to_server.py" --url "$SERVER" --health; then
  echo "Backend not reachable. Is serve.py running?" >&2
  exit 1
fi

echo "Starting live upload (Ctrl-C to stop) ..."
exec python3 "$SCRIPT_DIR/pi_upload_to_server.py" "${ARGS[@]}"