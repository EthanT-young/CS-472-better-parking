#!/usr/bin/env python3
"""Mode 2: run the model on the Pi and send only the results, so images never leave the device.

Reuses the ML team's own code (the ml/parking package on main) instead of copying it, so the Pi
decides "occupied" exactly the way ml/parking/serve.py does, for front and elevated cameras.
Point ML_DIR at a checkout of the repo's ml/ folder; the camera layout is ML_DIR/cameras/<id>.json.

Results go to the existing POST {API_URL}/spaces as [{"space_id", "occupied"}]. The API only
accepts space ids listed for this device in DEVICE_SPOTS, so add the camera's stall ids there.
Stalls the camera can't see (occupied is None) are left out, the same as the server route.
"""

import os
import sys
import time

import requests

from camera import API_URL, CAMERA_ID, auth_headers, capture_array, open_camera, sleep_until_next, sleep_until_four

ML_DIR = os.path.expanduser(os.getenv("ML_DIR", "~/UNLV-parking-ml/ml"))
MODEL_PATH = os.getenv("PARKING_MODEL", os.path.join(ML_DIR, "models/parking_detector.pt"))
MIN_CONFIDENCE = float(os.getenv("MIN_CONFIDENCE", "0.5"))

sys.path.insert(0, ML_DIR)
from parking.camera_config import detector_size, for_frame, load_camera  # noqa: E402
from parking.camera_inference import elevated_result, front_result  # noqa: E402
from parking.predict import ParkingDetector  # noqa: E402


def make_runner(config, width, height):
    """Returns a function frame -> camera result, built once for this camera and frame size.
    for_frame fails here, at startup, if the frame's aspect ratio doesn't match the layout."""
    camera = for_frame(config, width, height)
    if camera["view"] == "elevated":
        return lambda frame: elevated_result(CAMERA_ID, camera, frame)

    detector = ParkingDetector(MODEL_PATH)
    imgsz = detector_size(width, height, camera["detector_imgsz"])
    model_name = os.path.splitext(os.path.basename(MODEL_PATH))[0]

    def run(frame):
        start = time.perf_counter()
        detections = detector.get_detections(frame, min_confidence=MIN_CONFIDENCE, imgsz=imgsz)
        inference_ms = round((time.perf_counter() - start) * 1000, 1)
        response, _ = front_result(CAMERA_ID, camera, detections, imgsz, inference_ms, model_name)
        return response
    return run


def main():
    config = load_camera(CAMERA_ID)
    camera = open_camera()
    first = capture_array(camera)
    run = make_runner(config, first.shape[1], first.shape[0])
    run(first)  # the first inference is slow; get it out of the way

    url = f"{API_URL}/spaces"
    print(f"{config['view']} camera {CAMERA_ID}; sending results to {url}", flush=True)
    while True:
        started = time.monotonic()
        result = run(capture_array(camera))
        sleep_until_four(started)  # second picture 4 seconds after the first
        result4 = run(capture_array(camera))

        # A spot is only occupied if it was occupied in BOTH pictures; if just one says
        # occupied, it's sent as free. Spots either picture couldn't see (None) are left out.
        occupied4 = {s["spot_id"]: s["occupied"] for s in result4["spots"]}
        updates = []
        for s in result["spots"]:
            first, second = s["occupied"], occupied4.get(s["spot_id"])
            if first is None or second is None:
                continue
            updates.append({"space_id": s["spot_id"], "occupied": first and second})

        occupied = sum(u["occupied"] for u in updates)
        line = (f"occupied={occupied} free={len(updates) - occupied} "
                f"unknown={len(result['spots']) - len(updates)} "
                f"(first picture {result['occupied']} occupied, second {result4['occupied']}) "
                f"inference={result['inference_ms']:.0f}+{result4['inference_ms']:.0f}ms")
        if updates:
            try:
                response = requests.post(url, headers=auth_headers(), json=updates, timeout=15)
                line += f" -> {response.status_code}"
                if not response.ok:
                    line += f" {response.text[:200]}"
            except requests.RequestException as error:
                line += f" -> send failed: {error}"
        print(line, flush=True)

        sleep_until_next(started)


if __name__ == "__main__":
    main()
