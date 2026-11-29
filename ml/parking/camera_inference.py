"""
Camera-level inference shared by the inference service (serve.py) and the setup GUI (gui.py).

Both call these functions, so a camera gives the same answer wherever it is checked.

    front      the detector counts vehicles inside the camera's regions and checks each stall for overlap
    elevated   the classifier decides each stall; the vehicle detector is not used
"""

import threading
import time

from .camera_config import camera_summary, for_frame
from .elevated import ElevatedClassifier, classify_frame, totals

_classifier = None
_classifier_lock = threading.Lock()
_run_lock = threading.Lock()  # the classifier isn't safe to call from several threads at once


def get_classifier():
    """The elevated classifier, loaded on first use. Raises FileNotFoundError if its weights are missing."""
    global _classifier
    with _classifier_lock:
        if _classifier is None:
            _classifier = ElevatedClassifier()
        return _classifier


def classifier_loaded():
    return _classifier


def spot_json(spot, method, score):
    """One stall as the API returns it. occupied is true, false, or null when the stall is unknown."""
    return {"spot_id": spot["spot_id"], "occupied": spot["occupied"], "method": method, "score": score}


def result_json(camera_id, view, model, inference_ms, spots, count=None):
    """The camera response. Front and elevated cameras return the same fields."""
    counts = totals(spots)
    return {
        "count": counts["occupied"] if count is None else count,
        "count_meaning": "vehicles" if view == "front" else "occupied_spots",
        "camera_id": camera_id,
        "view": view,
        "model": model,
        "inference_ms": inference_ms,
        "occupied": counts["occupied"],
        "free": counts["free"],
        "unknown": counts["unknown"],
        "spots": spots,
    }


def front_result(camera_id, config, detections, imgsz, inference_ms, model_name):
    """
    A front camera. Only vehicles inside the regions are counted, and each stall is checked
    for overlap with them. config must be the camera's layout for this frame (see for_frame).
    Returns (response, camera_summary) so callers can add per-vehicle flags if they need them.
    """
    summary = camera_summary(config, detections)
    response = result_json(
        camera_id, "front", {"name": model_name, "detector_imgsz": imgsz}, inference_ms,
        [spot_json(s, "overlap", s["overlap"]) for s in summary["spots"]],
        count=len(summary["in_rois"]),
    )
    return response, summary


def elevated_result(camera_id, classifier, camera, img):
    """An elevated camera. The classifier decides each stall. camera must already be for this frame."""
    start = time.perf_counter()
    with _run_lock:
        spots = classify_frame(classifier, img, camera)
    inference_ms = round((time.perf_counter() - start) * 1000, 1)
    response = result_json(
        camera_id, "elevated", classifier.info, inference_ms,
        [spot_json(s, "classifier", s["confidence"]) for s in spots],
    )
    return response, spots


def prepare(config, width, height):
    """The camera's layout in pixels for a frame of this size. Raises ValueError on a shape mismatch."""
    return for_frame(config, width, height)
