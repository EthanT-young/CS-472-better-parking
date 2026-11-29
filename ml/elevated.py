"""
Occupancy for elevated cameras: one classifier call per visible parking spot.

A front camera counts vehicles with the detector, then checks each spot for overlap. An elevated
camera has a clear view of each space, so the classifier looks at each space directly. It is
trained on PKLot crops (see train_pklot_cls.py), and each spot is cut out the same way.

The weights file defaults to ml/models/elevated_spot_cls.pt. Set PARKING_ELEVATED_MODEL to use
another file. Each result records the model's name and a short SHA-256 of its weights, so a
stored result can always be traced to the model that produced it.
"""

import hashlib
import os
from pathlib import Path

from camera_config import spot_visible
from spot_crops import crop_space

ML_DIR = Path(__file__).resolve().parent
DEFAULT_WEIGHTS = ML_DIR / "models" / "elevated_spot_cls.pt"
CLASSIFY_SIZE = 128  # the input size the classifier was trained at
# A call below this confidence is reported as unknown (occupied None), not as occupied or free.
MIN_CONFIDENCE = 0.70
LABELS = ["empty", "occupied"]


class ElevatedClassifier:
    def __init__(self, weights=None):
        from ultralytics import YOLO  # deferred: importing ultralytics is slow

        path = Path(weights or os.environ.get("PARKING_ELEVATED_MODEL", DEFAULT_WEIGHTS))
        if not path.is_file():
            raise FileNotFoundError(f"Elevated classifier not found: {path}")
        self.model = YOLO(str(path))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.info = {"name": path.stem, "sha256": digest[:12]}

    def classify(self, crops):
        """Return (occupied, confidence) for each crop, in order."""
        results = self.model.predict(crops, imgsz=CLASSIFY_SIZE, verbose=False)
        out = []
        for result in results:
            label = self.model.names[int(result.probs.top1)]
            out.append((label == "occupied", float(result.probs.top1conf)))
        return out


def classify_frame(classifier, frame, camera):
    """
    One status dict per spot: spot_id, occupied (True, False, or None when the spot lies outside
    every region), and confidence. camera must already be in pixels for this frame (see for_frame).
    """
    visible = [s for s in camera["spots"] if spot_visible(camera, s["polygon"])]
    crops = [crop_space(frame, s["polygon"]) for s in visible]
    results = classifier.classify(crops) if crops else []
    by_id = {s["spot_id"]: result for s, result in zip(visible, results)}

    spots = []
    for s in camera["spots"]:
        if s["spot_id"] in by_id:
            occupied, confidence = by_id[s["spot_id"]]
            if confidence < MIN_CONFIDENCE:
                occupied = None  # too unsure to say either way
            spots.append({"spot_id": s["spot_id"], "occupied": occupied, "confidence": round(confidence, 3)})
        else:
            spots.append({"spot_id": s["spot_id"], "occupied": None, "confidence": None})
    return spots


def totals(spots):
    """occupied, free and unknown counts for a list from classify_frame."""
    occupied = sum(1 for s in spots if s["occupied"] is True)
    unknown = sum(1 for s in spots if s["occupied"] is None)
    return {"occupied": occupied, "free": len(spots) - occupied - unknown, "unknown": unknown}
