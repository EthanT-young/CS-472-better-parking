"""
Where the project's files live. Every module gets its folders from here, so nothing else computes them.

ML_DIR is the ml/ folder. The data folders sit next to the code:
    models/    detector and classifier weights (git-ignored, see README)
    cameras/   one layout file per camera (tracked)
    datasets/  training data and test images (git-ignored)
    runs/      training and evaluation output (git-ignored)
"""

from pathlib import Path

ML_DIR = Path(__file__).resolve().parents[1]
MODELS_DIR = ML_DIR / "models"
CAMERA_DIR = ML_DIR / "cameras"
DATASETS_DIR = ML_DIR / "datasets"
RUNS_DIR = ML_DIR / "runs"
WEB_DIR = Path(__file__).resolve().parent / "web"

DEFAULT_DETECTOR = MODELS_DIR / "parking_detector.pt"
DEFAULT_CLASSIFIER = MODELS_DIR / "elevated_spot_cls.pt"

# Image files the tools accept
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
