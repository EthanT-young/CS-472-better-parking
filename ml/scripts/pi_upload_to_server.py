#!/usr/bin/env python3
"""
Pi -> backend inference client. Lives in ml/scripts/.

Grabs a frame from the local camera every --interval seconds, JPEG-encodes it,
and POSTs it to serve.py's /predict endpoint. The server does the inference,
so this stays light on the Pi.

    python3 pi_upload_to_server.py --url http://192.168.1.50:8001 --interval 15
    python3 pi_upload_to_server.py --url http://... --camera-id cam1
    python3 pi_upload_to_server.py --url http://... --once     # single shot
    python3 pi_upload_to_server.py --url http://... --health   # readiness check

Install deps on the Pi:
    pip install opencv-python requests
"""

import argparse
import sys
import time
from pathlib import Path

import cv2
import requests


DEFAULT_SERVER = "http://127.0.0.1:8001"
DEFAULT_SOURCE = 0
# Camera capture resolution. Lower = smaller uploads and less server work.
CAPTURE_WIDTH = 1280
CAPTURE_HEIGHT = 720
# Re-sent JPEG quality (1-100). 80 keeps size reasonable without visible artifacts.
JPEG_QUALITY = 80


def open_source(source):
    if isinstance(source, str) and source.isdigit():
        source = int(source)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {source!r}")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAPTURE_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAPTURE_HEIGHT)
    return cap


def grab_jpeg(cap):
    """Read one frame and return it as JPEG bytes, or raise."""
    ok, frame = cap.read()
    if not ok or frame is None:
        raise RuntimeError("Camera returned no frame")
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise RuntimeError("JPEG encode failed")
    return buf.tobytes()


def check_health(base_url):
    url = base_url.rstrip("/") + "/health"
    r = requests.get(url, timeout=10)
    r.raise_for_status()
    return r.json()


def post_frame(base_url, jpeg_bytes, conf, camera_id=None, view=None, classes=None):
    """POST one JPEG to /predict and return the parsed JSON response."""
    params = {"conf": conf}
    if camera_id:
        params["camera_id"] = camera_id
    if view:
        params["view"] = view
    if classes:
        # FastAPI list[int] query param: repeat the key, e.g. classes=2&classes=3
        params["classes"] = classes
    files = {"image": ("frame.jpg", jpeg_bytes, "image/jpeg")}
    r = requests.post(base_url.rstrip("/") + "/predict", params=params, files=files, timeout=60)
    r.raise_for_status()
    return r.json()


def summarize(response):
    """One-line summary that works for plain and camera responses."""
    if "camera_id" not in response:
        return f"vehicles={response['count']}  ({response.get('inference_ms', '?')} ms)"
    parts = [f"count={response.get('count')} ({response.get('count_meaning')})"]
    if "occupied" in response:
        parts.append(f"occupied={response['occupied']} free={response['free']} unknown={response['unknown']}")
    if "inference_ms" in response:
        parts.append(f"{response['inference_ms']} ms")
    return "  ".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Upload Pi camera frames to the parking backend")
    parser.add_argument("--url", default=DEFAULT_SERVER, help="Base URL of serve.py")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="Camera index or RTSP/HTTP URL")
    parser.add_argument("--interval", type=float, default=15.0, help="Seconds between uploads")
    parser.add_argument("--conf", type=float, default=0.5, help="Confidence threshold sent to the server")
    parser.add_argument("--camera-id", default=None, help="Camera id for spot-level results (e.g. cam1)")
    parser.add_argument("--view", default=None, choices=["front", "elevated"],
                        help="Optional check; must match the camera's configured view")
    parser.add_argument("--classes", type=int, nargs="+", default=None,
                        help="Class IDs to detect (default server-side: 2 3 5 7)")
    parser.add_argument("--once", action="store_true", help="Upload one frame and exit")
    parser.add_argument("--health", action="store_true", help="Hit /health and exit")
    args = parser.parse_args()

    if args.health:
        info = check_health(args.url)
        print(f"OK  model={info.get('model')}  device={info.get('device')}  "
              f"classes={info.get('classes')}  views={info.get('views')}")
        return

    cap = open_source(args.source)
    # If using a camera_id, sanity-check the server agrees on the view.
    if args.camera_id:
        try:
            info = check_health(args.url)
            print(f"Server OK. Device={info.get('device')}, views={info.get('views')}")
        except requests.RequestException as e:
            print(f"Warning: could not reach /health: {e}")

    session_note = "single shot" if args.once else f"every {args.interval:.0f}s"
    print(f"Uploading to {args.url} ({session_note}). Ctrl-C to stop.")

    try:
        while True:
            cycle_start = time.perf_counter()
            try:
                jpeg = grab_jpeg(cap)
            except RuntimeError as e:
                print(f"[{time.strftime('%H:%M:%S')}] capture failed: {e}; retrying...")
                time.sleep(args.interval)
                continue

            try:
                response = post_frame(
                    args.url, jpeg, conf=args.conf,
                    camera_id=args.camera_id, view=args.view, classes=args.classes,
                )
            except requests.HTTPError as e:
                body = e.response.text if e.response is not None else ""
                code = e.response.status_code if e.response is not None else "?"
                print(f"[{time.strftime('%H:%M:%S')}] HTTP {code}: {body}")
                time.sleep(args.interval)
                continue
            except requests.RequestException as e:
                print(f"[{time.strftime('%H:%M:%S')}] request failed: {e}")
                time.sleep(args.interval)
                continue

            print(f"[{time.strftime('%H:%M:%S')}] {summarize(response)}")

            if args.once:
                return
            elapsed = time.perf_counter() - cycle_start
            time.sleep(max(0.0, args.interval - elapsed))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        cap.release()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Fatal: {e}", file=sys.stderr)
        sys.exit(1)