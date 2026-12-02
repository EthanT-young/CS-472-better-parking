import io
import os
import time


from picamera2 import Picamera2

# Settings come from environment variables (see parking-cam.env.example) so the token stays out of git
API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")
CAMERA_ID = os.getenv("CAMERA_ID", "cam1")              # must match ml/cameras/<id>.json
DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "")            # the raw token, not its hash
INTERVAL = float(os.getenv("INTERVAL_SECONDS", "10"))
# Native resolution of the Global Shutter Camera (imx296); aspect ratio must match reference_size in the camera JSON
WIDTH = int(os.getenv("FRAME_WIDTH", "1456"))
HEIGHT = int(os.getenv("FRAME_HEIGHT", "1088"))
INTERVAL4 = float(os.getenv("INTERVAL4_SECONDS", "4"))


def auth_headers():
    return {"Authorization": f"Bearer {DEVICE_TOKEN}"}


def open_camera():
    """Open the camera once and reuse it; only one process can hold it at a time."""
    camera = Picamera2()
    # "RGB888" gives a numpy array in BGR order, which is what OpenCV and YOLO expect
    camera.configure(camera.create_still_configuration(main={"size": (WIDTH, HEIGHT), "format": "RGB888"}))
    camera.start()
    time.sleep(2)  # let auto-exposure settle, or the first frame comes out dark
    return camera


def capture_jpeg(camera):
    """One frame as JPEG bytes, kept in memory so the SD card isn't written every few seconds."""
    stream = io.BytesIO()
    camera.capture_file(stream, format="jpeg")
    return stream.getvalue()


def capture_array(camera):
    """One frame as a (HEIGHT, WIDTH, 3) BGR numpy array."""
    return camera.capture_array("main")


def sleep_until_next(started):
    """Sleep so frames are INTERVAL apart, however long the capture and upload took."""
    time.sleep(max(0.0, INTERVAL - (time.monotonic() - started)))

def sleep_until_four(started):
    """Sleep so frames are INTERVAL4 apart, however long the capture and upload took."""
    time.sleep(max(0.0, INTERVAL4 - (time.monotonic() - started)))