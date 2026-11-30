# Pi camera scripts

Runs on the Raspberry Pi 5 with the Global Shutter Camera (imx296, 1456x1088, monochrome).

| Script | What it does | Needs on the Pi |
|---|---|---|
| `upload_snapshots.py` | Sends each frame to `POST /camera/{id}/predict`; the API runs the ML server and writes `parking.spaces` | system Python only |
| `detect_local.py` | Runs YOLO on the Pi and sends only `[{space_id, occupied}]` to `POST /spaces` | ultralytics + a checkout of the repo (main) |
| `live_view.sh` | Streams live video for aiming and focusing; pauses whichever service is running | nothing extra |

Run one capture mode at a time: only one process can open the camera, and the two services are
marked `Conflicts=` so starting one stops the other.

## Setup (once)

From the laptop, copy the folder to the Pi:

```bash
ssh p-cam1-user@100.120.154.13 'mkdir -p ~/UNLV-parking'
scp -r ~/Projections/UNLV-parking/pi p-cam1-user@100.120.154.13:~/UNLV-parking/
```

On the Pi:

```bash
sudo apt install -y python3-picamera2 python3-requests
cd ~/UNLV-parking/pi
sudo install -m 600 parking-cam.env.example /etc/parking-cam.env
sudo nano /etc/parking-cam.env        # API_URL, CAMERA_ID, DEVICE_TOKEN
chmod +x live_view.sh
```

Only for `detect_local.py`, also:

```bash
git clone https://github.com/EthanT-young/CS-472-better-parking.git ~/UNLV-parking-ml
cd ~/UNLV-parking-ml/ml && python3 scripts/updateModel.py  # downloads models/parking_detector.pt
# The camera layout is ~/UNLV-parking-ml/ml/cameras/<CAMERA_ID>.json (cam1 is the 1456x1088 front view)
cd ~/UNLV-parking/pi
python3 -m venv --system-site-packages .venv              # system packages = picamera2
.venv/bin/pip install ultralytics opencv-python-headless
```

The API only accepts space ids listed for this Pi in `DEVICE_SPOTS` (in `api/.env`), so add the
camera's stall ids there, e.g. `DEVICE_SPOTS='{"pi-1": [1, 2, 3]}'`.

## Run by hand first

```bash
cd ~/UNLV-parking/pi
set -a; source <(sudo cat /etc/parking-cam.env); set +a   # load the settings into this shell
python3 upload_snapshots.py                               # or: .venv/bin/python detect_local.py
```

## Start on boot

```bash
sudo cp ~/UNLV-parking/pi/systemd/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now parking-upload    # or parking-detect
journalctl -u parking-upload -f               # watch its output
```

Switch modes with `sudo systemctl disable --now parking-upload && sudo systemctl enable --now parking-detect`.

## Live view

```bash
~/UNLV-parking/pi/live_view.sh
# on the laptop:
ffplay -fflags nobuffer -flags low_delay -framedrop tcp://p-cam1:8888
```
