#!/usr/bin/env python3
"""
Web GUI for running, training, and testing the parking detection model.

    python -m parking.gui            # then open http://127.0.0.1:8000

Serves the frontend in web/ and a small JSON API:
  GET  /api/browse         list sub-folders and images in a folder
  GET  /api/image          serve an image file
  GET  /api/models         list available .pt weights
  POST /api/predict        run the detector on an image, returns detections as JSON
                           (each has bbox [x1, y1, x2, y2], bottom_center [x, y], confidence, class_id, class_name)
  GET  /api/spots          fixed spot numbers and coordinates from parking/predict.py (PARKING_SPOTS)
  POST /api/spots/check    check spot points against the filtered detection boxes
  POST /api/camera-check   the camera result for an image, with layout and boxes for drawing
  PUT  /api/cameras/{id}/spots     replace a camera's spots
  PUT  /api/cameras/{id}/settings  set a camera's view and detector size
  GET  /api/cameras/{id}   a camera's spots and regions of interest (ROIs)
  PUT  /api/cameras/{id}/rois  replace a camera's ROIs (keeps its spots)
  POST /api/jobs/{name}    start train.py / test.py
  GET  /api/jobs/{name}    poll a job's status and log output
  POST /api/jobs/{name}/stop
"""

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .paths import IMAGE_EXTS, ML_DIR, WEB_DIR

app = FastAPI(title="Parking Model GUI")


def resolve(path):
    """Resolve a path relative to the ml/ directory."""
    return (ML_DIR / os.path.expanduser(path)).resolve()


# --- Files ---

@app.get("/api/browse")
def browse(path: str = "."):
    folder = resolve(path)
    if not folder.is_dir():
        raise HTTPException(404, f"Not a folder: {folder}")
    dirs, images = [], []
    try:
        for p in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
            if p.name.startswith("."):
                continue
            if p.is_dir():
                dirs.append(p.name)
            elif p.suffix.lower() in IMAGE_EXTS:
                images.append(p.name)
    except PermissionError:
        raise HTTPException(403, f"Permission denied: {folder}")
    return {"path": str(folder), "parent": str(folder.parent), "dirs": dirs, "images": images}


@app.get("/api/image")
def image(path: str):
    file = resolve(path)
    if file.suffix.lower() not in IMAGE_EXTS or not file.is_file():
        raise HTTPException(404, "Image not found")
    return FileResponse(file)


@app.get("/api/models")
def models():
    found = sorted(ML_DIR.glob("models/*.pt")) + sorted(ML_DIR.glob("runs/**/weights/*.pt"))
    return [str(p.relative_to(ML_DIR)) for p in found]


# --- Inference ---

_detectors = {}
_detector_lock = threading.Lock()


class PredictRequest(BaseModel):
    path: str
    model: str = "models/parking_detector.pt"  # relative to ml/
    classes: list[int] = [2, 3, 5, 7]
    conf: float = 0.5


def run_detector(path, model, classes, conf, imgsz_override=None):
    """
    Run a model on an image in the project. Returns (detections, width, height). The detector runs
    at the image's own resolution unless imgsz_override is given.
    """
    from .predict import ParkingDetector  # deferred: importing ultralytics is slow
    import cv2
    from .camera_config import detector_size

    image_path = resolve(path)
    model_path = resolve(model)
    if not image_path.is_file():
        raise HTTPException(404, f"Image not found: {image_path}")
    if not model_path.is_file():
        raise HTTPException(404, f"Model not found: {model_path}")

    height, width = cv2.imread(str(image_path)).shape[:2]
    imgsz = detector_size(width, height, imgsz_override)
    with _detector_lock:
        # One detector per weights file (classes are passed per call). Reload if the file
        # changed, e.g. a training run saved new weights over it.
        key = str(model_path)
        mtime = model_path.stat().st_mtime
        if key not in _detectors or _detectors[key][0] != mtime:
            _detectors[key] = (mtime, ParkingDetector(key))
        detector = _detectors[key][1]
        detections = detector.get_detections(str(image_path), min_confidence=conf, classes=classes, imgsz=imgsz)
    return detections, width, height


@app.post("/api/predict")
def predict(req: PredictRequest):
    detections, _, _ = run_detector(req.path, req.model, req.classes, req.conf)
    return {"detections": detections, "count": len(detections)}


class SpotCoordinate(BaseModel):
    spot_number: int
    coordinate: tuple[int, int]


class DetectionBox(BaseModel):
    bbox: tuple[int, int, int, int]


class SpotCheckRequest(BaseModel):
    # Original image size, so points outside the image come back as unknown (None)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    detections: list[DetectionBox] = Field(default_factory=list)
    # Omission uses parking/predict.py's configuration; [] explicitly checks no spots.
    spots: list[SpotCoordinate] | None = None


@app.get("/api/spots")
def parking_spots():
    from .predict import PARKING_SPOTS

    return {"spots": [
        {"spot_number": spot.spot_number, "coordinate": spot.coordinate}
        for spot in PARKING_SPOTS
    ]}


@app.post("/api/spots/check")
def check_spots(req: SpotCheckRequest):
    """Check spot points against the boxes the GUI is showing, without rerunning the model.

    The GUI sends its confidence/class-filtered boxes, so the statuses match what's drawn.
    Uses the same check_parking_spots() as parking/predict.py.
    """
    from .predict import ParkingSpot, check_parking_spots

    spots = None if req.spots is None else [
        ParkingSpot(spot.spot_number, spot.coordinate) for spot in req.spots
    ]
    if spots is not None and len({spot.spot_number for spot in spots}) != len(spots):
        raise HTTPException(422, "Each parking spot must have a unique spot number")
    detections = [{"bbox": box.bbox} for box in req.detections]
    return {"spots": check_parking_spots(detections, (req.width, req.height), spots)}


# Masks are turned off: spots are checked against the boxes directly (POST /api/spots/check).
# class MaskRequest(BaseModel):
#     width: int = Field(gt=0, le=16384)
#     height: int = Field(gt=0, le=16384)
#     detections: list[DetectionBox] = Field(default_factory=list)
#     # Omission uses parking/predict.py's configuration; [] explicitly checks no spots.
#     spots: list[SpotCoordinate] | None = None
#
#
# @app.post("/api/mask")
# def parking_mask(req: MaskRequest):
#     """Reuse predict.py's binary mask logic without another model inference.
#
#     The GUI supplies original-image dimensions and its confidence/class-filtered
#     boxes, so both the displayed mask and spot checks use the same detections.
#     """
#     import cv2
#     import numpy as np
#     from .predict import ParkingSpot, check_parking_spots, create_mask
#
#     if req.width * req.height > 40_000_000:
#         raise HTTPException(422, "Image must contain at most 40 million pixels")
#     spots = None if req.spots is None else [
#         ParkingSpot(spot.spot_number, spot.coordinate) for spot in req.spots
#     ]
#     if spots is not None and len({spot.spot_number for spot in spots}) != len(spots):
#         raise HTTPException(422, "Each parking spot must have a unique spot number")
#     # create_mask only uses the image's shape; no image colors are needed here.
#     image_shape = np.empty((req.height, req.width), dtype=np.uint8)
#     mask = create_mask(image_shape, [{"bbox": box.bbox} for box in req.detections])
#     success, png = cv2.imencode(".png", mask)
#     if not success:
#         raise HTTPException(500, "Could not encode the detection mask")
#     return {
#         "width": req.width,
#         "height": req.height,
#         "mask": "data:image/png;base64," + base64.b64encode(png.tobytes()).decode("ascii"),
#         "spots": check_parking_spots(mask, spots),
#     }


class CameraCheckRequest(PredictRequest):
    camera_id: str


@app.post("/api/camera-check")
def camera_check(req: CameraCheckRequest):
    """
    The same result as serve.py's /predict with camera_id (from camera_inference), plus the layout
    and boxes the Predict tab draws. Setup-only tool: nothing here changes the stored layout.
    """
    import cv2
    from .camera_config import CameraConfigError, detector_size, for_frame, load_camera
    from .camera_inference import elevated_result, front_result

    try:
        config = load_camera(req.camera_id)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except CameraConfigError as error:
        raise HTTPException(500, str(error))

    image_path = resolve(req.path)
    if not image_path.is_file():
        raise HTTPException(404, f"Image not found: {image_path}")
    img = cv2.imread(str(image_path))
    if img is None:
        raise HTTPException(400, "Could not decode image")
    height, width = img.shape[:2]
    try:
        camera = for_frame(config, width, height)
    except ValueError as error:
        raise HTTPException(400, str(error))

    if config["view"] == "elevated":
        try:
            response = elevated_result(camera["camera_id"], camera, img)
        except FileNotFoundError as error:
            raise HTTPException(500, str(error))
        detections, flags = [], []
        spot_extras = [{"confidence": s["score"]} for s in response["spots"]]
    else:
        detections, _, _ = run_detector(req.path, req.model, req.classes, req.conf,
                                        imgsz_override=config["detector_imgsz"])
        response, summary = front_result(camera["camera_id"], camera, detections,
                                         detector_size(width, height, config["detector_imgsz"]), 0.0,
                                         Path(req.model).stem)
        flags = summary["flags"]
        spot_extras = [{"overlap": s["score"]} for s in response["spots"]]

    for detection, inside in zip(detections, flags):
        detection["in_roi"] = inside
    return {
        "detections": detections,
        "count": response["count"],
        "count_meaning": response["count_meaning"],
        "camera": {
            "camera_id": camera["camera_id"],
            "view": response["view"],
            "model": response["model"],
            "image_size": [width, height],
            "occupied": response["occupied"],
            "free": response["free"],
            "unknown": response["unknown"],
            "spots_total": len(response["spots"]),
            "vehicles_in_rois": response["count"] if response["view"] == "front" else len(detections),
            "rois": [{"name": r["name"], "corners": r["polygon"].tolist()} for r in camera["rois"]],
            "spots": [
                {**s, **extra, "corners": spot["polygon"].tolist()}
                for s, extra, spot in zip(response["spots"], spot_extras, camera["spots"])
            ],
        },
    }


# --- Camera regions (ROIs) ---

class RoisRequest(BaseModel):
    image_size: list[int]  # [width, height] of the image the regions were drawn on
    rois: list[dict]
    view: str | None = None  # set when a new camera's first save creates its file       # [{"name": str, "corners": [[x, y] x 4]}]


@app.get("/api/cameras/{camera_id}")
def get_camera(camera_id: str):
    from .camera_config import CameraConfigError, layout_pixels, load_camera  # local: keeps gui.py start-up light

    try:
        camera = layout_pixels(load_camera(camera_id))
    except FileNotFoundError:
        return {"camera_id": camera_id, "exists": False, "image_size": None, "spots": [], "rois": []}
    except ValueError as error:
        raise HTTPException(400, str(error))
    except CameraConfigError as error:
        raise HTTPException(500, str(error))
    # Pixel corners at the layout's reference size. The GUI rescales them to the image it draws on.
    return {
        "camera_id": camera_id,
        "exists": True,
        "view": camera["view"],
        "detector_imgsz": camera["detector_imgsz"],
        "image_size": list(camera["reference_size"]),
        "spots": [{"id": s["spot_id"], "corners": s["polygon"].tolist()} for s in camera["spots"]],
        "rois": [{"name": r["name"], "corners": r["polygon"].tolist()} for r in camera["rois"]],
    }


@app.put("/api/cameras/{camera_id}/rois")
def put_rois(camera_id: str, req: RoisRequest):
    from .camera_config import CameraConfigError, save_layout

    if len(req.image_size) != 2:
        raise HTTPException(400, "image_size must be [width, height]")
    try:
        camera = save_layout(camera_id, req.image_size, rois=req.rois, view=req.view)
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(400, f"Invalid regions: {error}")
    except CameraConfigError as error:
        raise HTTPException(500, str(error))
    return {"camera_id": camera_id, "rois": [r["name"] for r in camera["rois"]]}


class SpotsRequest(BaseModel):
    image_size: list[int]  # [width, height] of the image the spots were drawn on
    spots: list[dict]
    view: str | None = None  # set when a new camera's first save creates its file      # [{"id": int, "corners": [[x, y] x 4]}]


@app.put("/api/cameras/{camera_id}/spots")
def put_spots(camera_id: str, req: SpotsRequest):
    from .camera_config import CameraConfigError, save_layout

    if len(req.image_size) != 2:
        raise HTTPException(400, "image_size must be [width, height]")
    try:
        camera = save_layout(camera_id, req.image_size, spots=req.spots, view=req.view)
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(400, f"Invalid spots: {error}")
    except CameraConfigError as error:
        raise HTTPException(500, str(error))
    return {"camera_id": camera_id, "spots": [s["spot_id"] for s in camera["spots"]]}


class SettingsRequest(BaseModel):
    view: str | None = None           # "front" or "elevated"; None keeps the current value
    detector_imgsz: int | None = None  # multiple of 32, 128 to 2048; None keeps the current value


@app.put("/api/cameras/{camera_id}/settings")
def put_settings(camera_id: str, req: SettingsRequest):
    from .camera_config import CameraConfigError, set_settings

    try:
        set_settings(camera_id, view=req.view, detector_imgsz=req.detector_imgsz)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error))
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(400, f"Invalid settings: {error}")
    except CameraConfigError as error:
        raise HTTPException(500, str(error))
    return {"camera_id": camera_id, "view": req.view, "detector_imgsz": req.detector_imgsz}


# --- Training / testing jobs ---

class Job:
    def __init__(self, module):
        self.module = module  # run as a module so the parking package is importable
        self.proc = None
        self.log = ""
        self.command = None

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, args):
        cmd = [sys.executable, "-u", "-m", self.module]
        for flag, value in args.items():
            if str(value).strip():
                cmd += [f"--{flag}", str(value).strip()]
        self.command = " ".join(cmd[2:])
        self.log = f"$ {self.command}\n"
        self.proc = subprocess.Popen(cmd, cwd=ML_DIR, env=dict(os.environ, PYTHONUNBUFFERED="1"),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        fd = proc.stdout.fileno()
        while chunk := os.read(fd, 4096):
            self.log += chunk.decode(errors="replace")
        self.log += f"\n[process exited with code {proc.wait()}]\n"

    def stop(self):
        if self.running:
            os.killpg(self.proc.pid, signal.SIGINT)  # lets ultralytics shut down cleanly

    def status(self, since=0):
        code = None if self.proc is None else self.proc.poll()
        return {"running": self.running, "exit_code": code, "log": self.log[since:], "offset": len(self.log)}


JOBS = {"train": Job("training.train"), "test": Job("training.test")}


def get_job(name):
    if name not in JOBS:
        raise HTTPException(404, f"Unknown job: {name}")
    return JOBS[name]


@app.post("/api/jobs/{name}")
def start_job(name: str, args: dict[str, str | int | float]):
    job = get_job(name)
    if job.running:
        raise HTTPException(409, f"{name} is already running")
    job.start(args)
    return job.status()


@app.get("/api/jobs/{name}")
def job_status(name: str, since: int = 0):
    return get_job(name).status(since)


@app.post("/api/jobs/{name}/stop")
def stop_job(name: str):
    job = get_job(name)
    job.stop()
    return job.status()


app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Web GUI for the parking model")
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 to allow access from other machines")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    print(f"Open http://{args.host}:{args.port} in your browser")
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        for job in JOBS.values():
            job.stop()
