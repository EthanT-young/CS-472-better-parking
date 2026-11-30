#!/usr/bin/env bash
# Live view for aiming and focusing the lens. Run it on the Pi:
#     ./live_view.sh
# then on the laptop:
#     ffplay -fflags nobuffer -flags low_delay -framedrop tcp://p-cam1:8888
# Only one program can use the camera, so this pauses the capture service and restarts it on exit.
set -euo pipefail

PORT="${PORT:-8888}"
SERVICES=(parking-upload parking-detect)
paused=()

for service in "${SERVICES[@]}"; do
    if systemctl is-active --quiet "$service"; then
        sudo systemctl stop "$service"
        paused+=("$service")
    fi
done

resume() {
    for service in "${paused[@]}"; do
        sudo systemctl start "$service"
        echo "Restarted $service"
    done
}
trap resume EXIT

echo "Streaming on port $PORT. On your laptop run:"
echo "    ffplay -fflags nobuffer -flags low_delay -framedrop tcp://$(hostname):$PORT"
echo "Press Ctrl+C here to stop."
# --listen waits for one viewer; loop so you can close ffplay and reconnect
while true; do
    rpicam-vid -t 0 -n --inline --listen -o "tcp://0.0.0.0:$PORT" || true
done
