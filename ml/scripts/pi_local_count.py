#!/usr/bin/env python3
"""
Local-only vehicle counter for the Raspberry Pi.

Loads the parking detector once and counts vehicles in a single frame (or a
continuous loop with --loop). No image ever leaves the Pi, which is the point:
this is the privacy-preserving path.

    python3 pi_local_count.py                     # one frame, print count
    python3 pi_local_count.py --loop --interval 15
    python3 pi_local_count.py --save out.jpg      # write annotated frame
    python3 pi_local_count.py --source rtsp://... # use an IP camera instead

Lives in ml/scripts/. Requires the CS-472-better-parking repo on the Pi,
ultralytics, opencv-python. Weights are read from ml/models/parking_detector.pt
or pass --model.
"""

import argparse
import sys
import time
from pathlib import Path

ML_DIR = Path(__file__).resolve().parents[1]
if (ML_DIR / "parking").is_dir():
    sys.path.insert(0, str(ML_DIR))

import cv2  # noqa: E402
from ultralytics import YOLO  # noqa: E402

# Same class IDs the rest of the project uses for COCO: car, motorcycle, bus, truck.
VEHICLE_CLASSES = [2, 3, 5, 7]
DEFAULT_MODEL = ML_DIR / "models" / "parking_detector.pt"
DEFAULT_SOURCE = 0  # /dev/video0; use an int index or an RTSP/HTTP URL string


def open_source(source):
    """Return an opened VideoCapture. source is an int camera index or a URL string."""
    if isinstance(source, str) and source.isdigit():
        source = int(source)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {source!r}")
    return cap


def grab_frame(cap):
    ok, frame = cap.read()
    if not ok or frame is None:
        raise RuntimeError("Camera returned no frame")
    return frame


def count_vehicles(model, frame, conf, imgsz):
    """Run one inference and return (count, annotated_frame)."""
    result = model(frame, conf=conf, classes=VEHICLE_CLASSES, imgsz=imgsz, verbose=False)[0]
    return len(result.boxes), result.plot()


def main():
    parser = argparse.ArgumentParser(description="Privacy-preserving local vehicle counter")
    parser.add_argument("--model", default=str(DEFAULT_MODEL), help="Path to .pt weights")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE),
                        help="Camera index (0) or RTSP/HTTP URL")
    parser.add_argument("--conf", type=float, default=0.5, help="Confidence threshold")
    parser.add_argument("--imgsz", type=int, default=640, help="Inference input size (Pi: try 416 or 320)")
    parser.add_argument("--loop", action="store_true", help="Keep grabbing frames instead of one shot")
    parser.add_argument("--interval", type=float, default=15.0, help="Seconds between frames in --loop")
    parser.add_argument("--save", default=None, help="Write the annotated frame here (jpg/png)")
    args = parser.parse_args()

    model_path = Path(args.model)
    if not model_path.is_file():
        parser.error(f"Model not found: {model_path}\n"
                     f"Copy parking_detector.pt to {DEFAULT_MODEL} or pass --model.")

    print(f"Loading model {model_path} ...")
    model = YOLO(str(model_path))

    # Warm-up so the first real frame isn't 5x slower.
    import numpy as np
    model(np.zeros((args.imgsz, args.imgsz, 3), dtype=np.uint8),
          conf=args.conf, classes=VEHICLE_CLASSES, imgsz=args.imgsz, verbose=False)
    print("Model ready.")

    cap = open_source(args.source)
    try:
        if not args.loop:
            frame = grab_frame(cap)
            t0 = time.perf_counter()
            count, annotated = count_vehicles(model, frame, args.conf, args.imgsz)
            dt = (time.perf_counter() - t0) * 1000
            print(f"Vehicles detected: {count}  ({dt:.0f} ms)")
            if args.save:
                cv2.imwrite(args.save, annotated)
                print(f"Annotated frame saved to {args.save}")
            return

        print(f"Looping every {args.interval:.0f}s. Ctrl-C to stop.")
        while True:
            try:
                frame = grab_frame(cap)
            except RuntimeError as e:
                print(f"Frame read failed: {e}; retrying...")
                time.sleep(args.interval)
                continue
            t0 = time.perf_counter()
            count, annotated = count_vehicles(model, frame, args.conf, args.imgsz)
            dt = (time.perf_counter() - t0) * 1000
            print(f"[{time.strftime('%H:%M:%S')}] Vehicles: {count}  ({dt:.0f} ms)")
            if args.save:
                cv2.imwrite(args.save, annotated)
            time.sleep(max(0.0, args.interval - (time.perf_counter() - t0)))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        cap.release()


if __name__ == "__main__":
    main()