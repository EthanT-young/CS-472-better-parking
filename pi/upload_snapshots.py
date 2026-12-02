#!/usr/bin/env python3
"""Mode 1: send each frame to the API, which runs the ML server and writes parking.spaces.

    POST {API_URL}/camera/{CAMERA_ID}/predict   (multipart field "image", Bearer token)
"""

import time

import requests

from camera import API_URL, CAMERA_ID, auth_headers, capture_jpeg, open_camera, sleep_until_next


def main():
    camera = open_camera()
    url = f"{API_URL}/camera/{CAMERA_ID}/predict"
    print(f"Uploading frames to {url}", flush=True)

    while True:
        started = time.monotonic()
        image = capture_jpeg(camera)
        try:
            response = requests.post(
                url,
                headers=auth_headers(),
                files={"image": ("snapshot.jpg", image, "image/jpeg")},
                timeout=40,  # longer than the API's 30 s ML timeout, so we see its real 504
            )
            if response.ok:
                result = response.json()
                print(f"{response.status_code} occupied={result.get('occupied')} "
                      f"free={result.get('free')} unknown={result.get('unknown')}", flush=True)
            else:
                print(f"{response.status_code} {response.text[:200]}", flush=True)
        except requests.RequestException as error:
            # Wi-Fi drops shouldn't kill the loop; try again on the next frame
            print(f"upload failed: {error}", flush=True)
        sleep_until_next(started)


if __name__ == "__main__":
    main()
