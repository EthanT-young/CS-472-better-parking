#!/usr/bin/env bash
# Live view for aiming and focusing the lens. Run it on the Pi:
#     ./live_view.sh
# then on the laptop (it prints this line with the Pi's Tailscale IP filled in):
#     ffplay -fflags nobuffer -flags low_delay -framedrop tcp://<pi-tailscale-ip>:8888
# Only one program can use the camera, so this pauses the capture service and restarts it on exit.
# The stream has no login, so it only listens on the Pi's Tailscale address, not on campus Wi-Fi.
# Set LISTEN_ADDR to override (e.g. LISTEN_ADDR=0.0.0.0 on a trusted network).
set -euo pipefail

PORT="${PORT:-8888}"
WIDTH="${FRAME_WIDTH:-1456}"
HEIGHT="${FRAME_HEIGHT:-1088}"
SENSOR_MODE="${SENSOR_MODE:-2304:1296:10}"  # imx708_wide full-FOV mode
FPS="${FPS:-15}"
BITRATE="${BITRATE:-4000000}"  # 4 Mbit/s: sharp enough to focus, light enough for a Tailscale relay
LISTEN_ADDR="${LISTEN_ADDR:-$(tailscale ip -4 2>/dev/null | head -n 1 || true)}"
if [[ -z "$LISTEN_ADDR" ]]; then
    echo "No Tailscale IPv4 address found. Is Tailscale up? (sudo tailscale up)" >&2
    echo "To stream on another address anyway, run: LISTEN_ADDR=<address> $0" >&2
    exit 1
fi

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
# Ctrl+C can't be left to rpicam-vid: while it waits for a viewer it doesn't exit on Ctrl+C, and
# bash won't run a trap until a foreground child exits. So rpicam-vid runs in the background
# (where a script's children ignore Ctrl+C) and the script waits on it; `wait` returns as soon
# as Ctrl+C arrives, and stop() ends rpicam-vid itself (SIGKILL if it ignores SIGTERM).
pid=""
stop() {
    echo
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid" 2>/dev/null || true
        for _ in 1 2 3 4 5 6 7 8 9 10; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.2
        done
        kill -KILL "$pid" 2>/dev/null || true
    fi
    echo "Stopped."
    exit 130  # the EXIT trap still restarts paused services
}
trap stop INT TERM

echo "Streaming on $LISTEN_ADDR:$PORT. On your laptop run:"
echo "    ffplay -fflags nobuffer -flags low_delay -framedrop tcp://$LISTEN_ADDR:$PORT"
echo "Press Ctrl+C here to stop."
# --listen waits for one viewer; loop so you can close ffplay and reconnect
while true; do
    # Same sensor mode (full 2304x1296 readout, as upload_snapshots.py's still config picks) and
    # same 4:3 output size as the uploaded frames, so the framing matches what the ML sees
    rpicam-vid -t 0 -n --inline --listen --mode "$SENSOR_MODE" --width "$WIDTH" --height "$HEIGHT" \
        --framerate "$FPS" --bitrate "$BITRATE" -o "tcp://$LISTEN_ADDR:$PORT" &
    pid=$!
    wait "$pid" || true
    pid=""
done
