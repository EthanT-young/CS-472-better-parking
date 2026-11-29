"""
Per-camera configuration: parking spots and regions of interest (ROIs).

Each camera has a JSON file in ml/cameras/<camera_id>.json:

    {
      "coordinates": "normalized",
      "reference_size": [width, height],
      "occupied_overlap": 0.3,
      "spots": [
        {"id": 1, "corners": [[x1, y1], [x2, y2], [x3, y3], [x4, y4]]},
        ...
      ],
      "rois": [
        {"name": "left lane", "corners": [[x1, y1], [x2, y2], [x3, y3], [x4, y4]]},
        ...
      ]
    }

Corners are fractions of the frame, so x runs from 0 (left) to 1 (right) and y from 0 (top)
to 1 (bottom). Because of that, one layout works for any resolution with the same aspect ratio.
reference_size is the size of the frame the layout was drawn on. Frames of any size are scaled to
the layout at request time, as long as their aspect ratio matches reference_size.

Files written before this format used pixel corners with an "image_size" key. They still load,
and the first save rewrites them in the normalized format.

Spots and ROIs are convex four-corner polygons inside the frame. Spot ids must be unique.

ROIs limit which vehicles count. A vehicle is inside an ROI when the bottom-centre of its box
(where its wheels meet the ground) falls inside the ROI. With no ROIs, every vehicle counts.
Spot occupancy only uses vehicles inside an ROI. A spot is occupied when such a vehicle box
covers at least occupied_overlap (0 < value <= 1) of the spot's area.
"""

import json
import os
import re
from pathlib import Path

import cv2
import numpy as np

ML_DIR = Path(__file__).resolve().parent
CAMERA_DIR = ML_DIR / "cameras"
DEFAULT_OVERLAP = 0.3
CAMERA_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
# "front": a camera at street or garage height. Counts vehicles with the detector.
# "elevated": a camera mounted high above the lot. Classifies each spot's occupancy directly.
VIEWS = ("front", "elevated")
# The detector runs at the frame's own resolution by default. A camera can set detector_imgsz to
# a fixed size (a multiple of 32, from MIN_IMGSZ to MAX_IMGSZ) to trade speed for detail.
MIN_IMGSZ = 128
MAX_IMGSZ = 2048
ASPECT_TOLERANCE = 0.01  # frames may differ from the layout's aspect ratio by at most 1%
EDGE_TOLERANCE = 1e-6


class CameraConfigError(Exception):
    """The server's own camera config is broken. This is a server error, not a bad request."""


def _check_camera_id(camera_id):
    if not CAMERA_ID_PATTERN.fullmatch(camera_id):
        raise ValueError(f"Invalid camera id: {camera_id!r}")


def _check_aspect(width, height, reference_size):
    rw, rh = reference_size
    if abs((width / height) / (rw / rh) - 1) > ASPECT_TOLERANCE:
        raise ValueError(
            f"Image is {width}x{height}, which has a different aspect ratio from the layout's "
            f"{rw}x{rh}. Use a frame with the same shape."
        )


def _validate_fractions(polygon, label):
    """A normalized polygon: four corners, inside the frame, convex."""
    if polygon.shape != (4, 2):
        raise ValueError(f"{label} must have 4 corners")
    if not np.all(np.isfinite(polygon)):
        raise ValueError(f"{label} has non-finite coordinates")
    if np.any(polygon < -EDGE_TOLERANCE) or np.any(polygon > 1 + EDGE_TOLERANCE):
        raise ValueError(f"{label} extends outside the frame")
    if not cv2.isContourConvex(polygon.reshape(-1, 1, 2).astype(np.float32)):
        raise ValueError(f"{label} is not a convex polygon")
    return polygon


def _to_fractions(corners, label, width, height, legacy_pixels):
    polygon = np.array(corners, dtype=np.float64)
    if polygon.shape != (4, 2):
        raise ValueError(f"{label} must have 4 corners")
    if not np.all(np.isfinite(polygon)):
        raise ValueError(f"{label} has non-finite coordinates")
    if legacy_pixels:
        polygon = polygon / np.array([width, height], dtype=np.float64)
    return _validate_fractions(polygon.astype(np.float32), label)


def _parse(camera_id, config):
    """Turn a config dict (either format) into the internal form, with fractional polygons."""
    legacy = config.get("coordinates") != "normalized"
    size_key = "image_size" if legacy else "reference_size"
    width, height = (int(v) for v in config[size_key])
    if width <= 0 or height <= 0:
        raise ValueError("The reference size must be positive")
    overlap = float(config.get("occupied_overlap", DEFAULT_OVERLAP))
    if not 0 < overlap <= 1:
        raise ValueError("occupied_overlap must be greater than 0 and at most 1")
    view = config.get("view", "front")
    if view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
    imgsz = config.get("detector_imgsz")  # None means match the frame's resolution
    if imgsz is not None:
        imgsz = int(imgsz)
        if not (MIN_IMGSZ <= imgsz <= MAX_IMGSZ and imgsz % 32 == 0):
            raise ValueError(f"detector_imgsz must be a multiple of 32 from {MIN_IMGSZ} to {MAX_IMGSZ}, not {imgsz}")

    spots = []
    seen_ids = set()
    for entry in config.get("spots", []):
        spot_id = int(entry["id"])
        if spot_id in seen_ids:
            raise ValueError(f"Duplicate spot id {spot_id}")
        seen_ids.add(spot_id)
        polygon = _to_fractions(entry["corners"], f"Spot {spot_id}", width, height, legacy)
        spots.append({"spot_id": spot_id, "polygon": polygon})

    rois = []
    for index, entry in enumerate(config.get("rois", []), start=1):
        name = str(entry.get("name") or f"roi-{index}")
        polygon = _to_fractions(entry["corners"], f"ROI {name!r}", width, height, legacy)
        rois.append({"name": name, "polygon": polygon})

    return {
        "camera_id": camera_id,
        "reference_size": (width, height),
        "view": view,
        "detector_imgsz": imgsz,
        "occupied_overlap": overlap,
        "spots": spots,
        "rois": rois,
    }


def read_raw(camera_id):
    """Return the camera's config as stored in its JSON file, or None if it has no file yet."""
    _check_camera_id(camera_id)
    path = CAMERA_DIR / f"{camera_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CameraConfigError(f"Config for camera {camera_id!r} is invalid: {error}") from error


def load_camera(camera_id):
    """
    Load and validate a camera's config.

    Raises ValueError for an invalid camera id, FileNotFoundError for an unknown camera,
    and CameraConfigError if the config file itself is malformed.
    """
    _check_camera_id(camera_id)
    raw = read_raw(camera_id)
    if raw is None:
        raise FileNotFoundError(f"No config for camera {camera_id!r}")
    try:
        return _parse(camera_id, raw)
    except (KeyError, TypeError, ValueError) as error:
        raise CameraConfigError(f"Config for camera {camera_id!r} is invalid: {error}") from error


def for_frame(camera, width, height):
    """
    The camera's layout in pixels for a frame of this size. Raises ValueError if the frame's
    aspect ratio doesn't match the layout's.
    """
    _check_aspect(width, height, camera["reference_size"])
    scale = np.array([width, height], dtype=np.float32)
    return {
        **camera,
        "spots": [{"spot_id": s["spot_id"], "polygon": s["polygon"] * scale} for s in camera["spots"]],
        "rois": [{"name": r["name"], "polygon": r["polygon"] * scale} for r in camera["rois"]],
    }


def layout_pixels(camera):
    """The layout in pixels at its reference size. The GUI draws and edits in these coordinates."""
    width, height = camera["reference_size"]
    return for_frame(camera, width, height)


def _fractions_from_pixels(corners, label, width, height):
    """Corners the GUI sent in pixels of a width x height frame, as fractions of that frame."""
    polygon = np.array(corners, dtype=np.float64)
    if polygon.shape != (4, 2):
        raise ValueError(f"{label} must have 4 corners")
    if not np.all(np.isfinite(polygon)):
        raise ValueError(f"{label} has non-finite coordinates")
    if np.any(polygon < -EDGE_TOLERANCE * width) or np.any(polygon[:, 0] > width + EDGE_TOLERANCE * width) \
            or np.any(polygon[:, 1] > height + EDGE_TOLERANCE * height):
        raise ValueError(f"{label} extends outside the {width}x{height} frame")
    fractions = polygon / np.array([width, height], dtype=np.float64)
    _validate_fractions(fractions.astype(np.float32), label)
    return np.round(fractions, 6).tolist()


def save_rois(camera_id, image_size, rois, view=None):
    """Replace a camera's ROIs and keep its spots. Creates the file if the camera is new."""
    return save_layout(camera_id, image_size, rois=rois, view=view)


def save_spots(camera_id, image_size, spots, view=None):
    """Replace a camera's spots and keep its ROIs. Creates the file if the camera is new."""
    return save_layout(camera_id, image_size, spots=spots, view=view)


def save_layout(camera_id, image_size, spots=None, rois=None, view=None):
    """
    Write a camera's spots and/or ROIs. A list left as None keeps what is already saved.

    spots is a list of {"id": int, "corners": [[x, y] x 4]} and rois of {"name": str, "corners": ...},
    with pixel corners in a frame of image_size. They are stored as fractions of that frame.
    Raises ValueError for bad input, or when image_size's aspect ratio differs from the saved layout.
    """
    _check_camera_id(camera_id)
    width, height = int(image_size[0]), int(image_size[1])
    if width <= 0 or height <= 0:
        raise ValueError("image_size must be positive")

    try:
        existing = load_camera(camera_id)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        _check_aspect(width, height, existing["reference_size"])

    if spots is None:
        spots_out = [{"id": s["spot_id"], "corners": np.round(s["polygon"], 6).tolist()}
                     for s in (existing["spots"] if existing else [])]
    else:
        spots_out = [{"id": int(e["id"]),
                      "corners": _fractions_from_pixels(e["corners"], f"Spot {e['id']}", width, height)}
                     for e in spots]
    if rois is None:
        rois_out = [{"name": r["name"], "corners": np.round(r["polygon"], 6).tolist()}
                    for r in (existing["rois"] if existing else [])]
    else:
        rois_out = [{"name": str(e.get("name") or f"roi-{i}"),
                     "corners": _fractions_from_pixels(e["corners"], f"ROI {e.get('name')!r}", width, height)}
                    for i, e in enumerate(rois, start=1)]

    # The reference size stays fixed once a camera has a layout. Corners drawn on any frame of the
    # same shape are stored as fractions, so they don't change the reference.
    config = {
        "coordinates": "normalized",
        "reference_size": list(existing["reference_size"]) if existing else [width, height],
        "view": view if view is not None else (existing["view"] if existing else "front"),
        "detector_imgsz": existing.get("detector_imgsz") if existing else None,
        "occupied_overlap": existing["occupied_overlap"] if existing else DEFAULT_OVERLAP,
        "spots": spots_out,
        "rois": rois_out,
    }
    camera = _parse(camera_id, config)  # validate before anything is written

    CAMERA_DIR.mkdir(exist_ok=True)
    path = CAMERA_DIR / f"{camera_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config, indent=2) + "\n")
    os.replace(tmp, path)
    return camera


def set_settings(camera_id, view=None, detector_imgsz=None):
    """
    Change a camera's view and/or detector input size. Leave a setting as None to keep it.
    The camera must already have a config file.
    """
    _check_camera_id(camera_id)
    if view is not None and view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}, not {view!r}")
    raw = read_raw(camera_id)
    if raw is None:
        raise FileNotFoundError(f"No config for camera {camera_id!r}")
    config = dict(raw)
    if view is not None:
        config["view"] = view
    if detector_imgsz is not None:
        config["detector_imgsz"] = int(detector_imgsz) or None  # 0 means match the frame's resolution
    # Keep the file's own format, and check the result before writing it
    _parse(camera_id, config)
    path = CAMERA_DIR / f"{camera_id}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config, indent=2) + "\n")
    os.replace(tmp, path)


def spot_visible(camera, polygon):
    """True when a spot's centre is inside a region, or when the camera has no regions."""
    return not camera["rois"] or _inside_any_roi(camera, polygon.mean(axis=0))


def _inside_any_roi(camera, point):
    x, y = float(point[0]), float(point[1])
    return any(cv2.pointPolygonTest(roi["polygon"].reshape(-1, 1, 2), (x, y), False) >= 0
               for roi in camera["rois"])


def in_roi_flags(camera, detections):
    """One bool per detection: True when its bottom-centre is inside an ROI. With no ROIs, all True.
    camera must already be in pixels (see for_frame)."""
    if not camera["rois"]:
        return [True] * len(detections)
    flags = []
    for d in detections:
        x1, _, x2, y2 = d["bbox"]
        flags.append(_inside_any_roi(camera, ((x1 + x2) / 2, y2)))
    return flags


def vehicles_in_rois(camera, detections):
    """Keep only detections whose bottom-centre is inside an ROI. With no ROIs, keep everything."""
    return [d for d, inside in zip(detections, in_roi_flags(camera, detections)) if inside]


def spot_status(camera, detections):
    """
    One status dict per spot. occupied is True or False, or None when the spot can't be seen:
    if the camera has regions and the spot's centre lies outside all of them, the spot is unknown.
    camera must already be in pixels (see for_frame). detections should already be the vehicles
    inside the regions.
    """
    boxes = [
        np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.float32)
        for x1, y1, x2, y2 in (d["bbox"] for d in detections)
    ]
    statuses = []
    for spot in camera["spots"]:
        polygon = spot["polygon"]
        if camera["rois"] and not _inside_any_roi(camera, polygon.mean(axis=0)):
            statuses.append({"spot_id": spot["spot_id"], "occupied": None, "overlap": None})
            continue
        spot_area = cv2.contourArea(polygon)
        best = 0.0
        for box in boxes:
            overlap_area, _ = cv2.intersectConvexConvex(polygon, box)
            if spot_area > 0:
                best = max(best, overlap_area / spot_area)
        statuses.append({
            "spot_id": spot["spot_id"],
            "occupied": best >= camera["occupied_overlap"],
            "overlap": round(best, 3),
        })
    return statuses


def camera_summary(camera, detections):
    """Everything the service and the GUI report for one frame, from the same logic.
    camera must already be in pixels for this frame (see for_frame)."""
    flags = in_roi_flags(camera, detections)
    in_rois = [d for d, inside in zip(detections, flags) if inside]
    spots = spot_status(camera, in_rois)
    occupied = sum(1 for s in spots if s["occupied"] is True)
    unknown = sum(1 for s in spots if s["occupied"] is None)
    return {
        "flags": flags,
        "in_rois": in_rois,
        "spots": spots,
        "occupied": occupied,
        "unknown": unknown,
        "free": len(spots) - occupied - unknown,
    }


def detector_size(width, height, override=None):
    """
    The side length the detector runs at for a frame. With no override, that's the frame's own
    longest side, rounded up to a multiple of 32, so nothing is downscaled.
    """
    if override is not None:
        return override
    return -(-max(width, height) // 32) * 32
