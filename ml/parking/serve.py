#!/usr/bin/env python3
"""
Inference service for the backend. Loads the detector once at startup and keeps it in
memory, so each snapshot only pays for inference instead of Python and model startup.

    python -m parking.serve                      # http://127.0.0.1:8001
    python -m parking.serve --model models/parking_detector.pt --host 0.0.0.0 --port 8001

API:
  GET  /health    model path, device and class names; use as a readiness check
  POST /predict   multipart upload with the image in an "image" field, e.g.
                    curl -F image=@snapshot.jpg "http://127.0.0.1:8001/predict?conf=0.5&classes=2&classes=7"
                  returns {"count", "width", "height", "detections": [...]}
                  each detection has bbox [x1, y1, x2, y2], bottom_center (middle of the box's
                  bottom edge), confidence, class_id, class_name
                  (pixel coordinates in the uploaded image)

                  with camera_id=<id> (e.g. ?camera_id=garage-1) the camera's configured view decides
                  how the frame is read:
                    "front"     the detector counts vehicles inside the camera's regions and checks
                                each spot for overlap. count_meaning is "vehicles".
                    "elevated"  a classifier decides each spot's occupancy directly. count is the
                                number of occupied spots, and count_meaning is "occupied_spots".
                  Both return {"count", "count_meaning", "camera_id", "view", "inference_ms",
                  "occupied", "free", "unknown", "spots"}. Each spot is {spot_id, occupied, ...};
                  occupied is null (unknown) for a spot outside every region.
                  Optional view=<front|elevated> is checked against the camera's configured view,
                  and a mismatch returns 400. The camera's config is the source of truth.
"""

import os
import threading
import time
from contextlib import asynccontextmanager

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, Query, UploadFile

from pathlib import Path

from .camera_config import VIEWS, CameraConfigError, detector_size, for_frame, load_camera
from .camera_inference import classifier_loaded, elevated_result, front_result
from .paths import DEFAULT_DETECTOR
from .predict import ParkingDetector

MODEL_PATH = os.environ.get("PARKING_MODEL", str(DEFAULT_DETECTOR))
MAX_UPLOAD_BYTES = 20 * 1024 * 1024

detector = None
# The model is NOT(!!!) safe to call from multiple threads at once.
_lock = threading.Lock()



@asynccontextmanager
async def lifespan(app):
    global detector
    detector = ParkingDetector(MODEL_PATH)
    # First inference is slow, do one initial inference before snapshots arrive
    # Fake image for first run
    detector.get_detections(np.zeros((720, 1280, 3), dtype=np.uint8))
    print(f"Model loaded from {MODEL_PATH} on {device()}")
    # Load and warm the elevated classifier too, so the first elevated snapshot isn't slow.
    # A missing classifier file only stops elevated cameras from working, so the service still starts.
    try:
        # One stall covering the whole frame, so the classifier actually runs during warm-up
        whole_frame = np.array([[0, 0], [999, 0], [999, 749], [0, 749]], dtype=np.float32)
        elevated_result("warm-up", {"spots": [{"spot_id": 0, "polygon": whole_frame}], "rois": [],
                                    "reference_size": (1000, 750)},
                        np.zeros((750, 1000, 3), dtype=np.uint8))
        print(f"Elevated classifier loaded: {classifier_loaded().info}")
    except FileNotFoundError as error:
        print(f"Elevated classifier not loaded ({error}). Elevated cameras will return 500 until it is.")
    yield


app = FastAPI(title="Parking Inference", lifespan=lifespan)


def device():
    return str(detector.model.predictor.device)





@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": MODEL_PATH,
        "device": device(),
        "classes": detector.model.names,
        "views": list(VIEWS),
        "elevated_model": classifier_loaded().info if classifier_loaded() is not None else None,
    }


@app.post("/predict")
def predict(
    image: UploadFile = File(...),
    conf: float = Query(0.5, ge=0, le=1),
    classes: list[int] | None = Query(None, description="Class IDs to detect. Default: 2 3 5 7"),
    camera_id: str | None = Query(None, description="Camera whose spots to check (ml/cameras/<id>.json)"),
    view: str | None = Query(None, description="Optional check: must match the camera's configured view"),
):
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image is larger than 20 MB")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Could not decode image")

    height, width = img.shape[:2]
    if view is not None and camera_id is None:
        raise HTTPException(400, "view needs a camera_id")
    if view is not None and view not in VIEWS:
        raise HTTPException(400, f"view must be one of {', '.join(VIEWS)}")

    camera = None
    if camera_id is not None:
        try:
            config = load_camera(camera_id)
            if view is not None and view != config["view"]:
                raise HTTPException(400, f"Camera {camera_id!r} is configured as {config['view']!r}, "
                                         f"but the request says {view!r}")
            camera = for_frame(config, width, height)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error))
        except ValueError as error:
            raise HTTPException(400, str(error))
        except CameraConfigError as error:
            raise HTTPException(500, str(error))

    if camera is not None and camera["view"] == "elevated":
        try:
            response = elevated_result(camera_id, camera, img)
        except FileNotFoundError as error:
            raise HTTPException(500, str(error))
        return response

    start = time.perf_counter()
    with _lock:
        imgsz = detector_size(width, height, camera["detector_imgsz"] if camera is not None else None)
        detections = detector.get_detections(img, min_confidence=conf, classes=classes, imgsz=imgsz)
    inference_ms = round((time.perf_counter() - start) * 1000, 1)

    if camera is None:
        return {
            "count": len(detections),
            "width": width,
            "height": height,
            "inference_ms": inference_ms,
            "detections": detections,
        }

    # A front camera: only vehicles inside its regions are counted
    response, _ = front_result(camera_id, camera, detections, imgsz, inference_ms, Path(MODEL_PATH).stem)
    return response


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Inference service for the parking model")
    parser.add_argument("--model", default=MODEL_PATH, help="Path to model weights (or set PARKING_MODEL)")
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 if the backend runs on another machine")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    MODEL_PATH = args.model
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
