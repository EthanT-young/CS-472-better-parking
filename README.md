# Better Parking: Live Parking Availability for UNLV

Finding a spot in a UNLV parking garage often means circling floor after floor. **Better Parking** uses existing cameras (security cameras, webcams, or a Raspberry Pi) and a computer-vision model to see which stalls are taken, then shows open spots on a live map, so drivers know where to go before they arrive.

This is our CS 472 (Software Product Design and Development) project at the University of Nevada, Las Vegas.

## Demo

Live site: **https://cs-472-better-parking.vercel.app**

<table>
  <tr>
    <td width="50%"><img src="docs/images/tabletop-demo.webp" alt="Toy cars parked on a tabletop parking mat, with the Raspberry Pi camera pointed at them"></td>
    <td width="50%"><img src="docs/images/live-detection.webp" alt="Laptop showing the live camera view: each toy car has a detection box and its stall is marked occupied"></td>
  </tr>
  <tr>
    <td align="center"><b>Tabletop demo:</b> a Raspberry Pi camera watches toy cars on a parking mat.</td>
    <td align="center"><b>Live detection:</b> the detector boxes each car and reports which stalls are occupied.</td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/pi-camera-garage.webp" alt="Raspberry Pi in a white case with its camera, taped to a pillar in a UNLV parking garage next to a battery pack" width="60%"><br>
  <b>In the garage:</b> the Pi and camera mounted on a pillar during a test in a campus parking garage.
</p>

### Detection examples

Each camera gets a layout drawn once in the setup GUI: a region to watch and an outline for every stall. After that, each new picture is checked against the layout. License plates are blurred in all of these pictures.

<table>
  <tr>
    <td width="50%"><img src="docs/images/street-view-outline.webp" alt="Garage camera at street level: a green region around a row of parked cars, with a dashed outline drawn on the floor of each stall"></td>
    <td width="50%"><img src="docs/images/street-view-detected.webp" alt="The same garage row after detection: each car has a labeled box, stalls with a car are shaded red, and the empty stall 5 is outlined in green"></td>
  </tr>
  <tr>
    <td align="center"><b>Street view, layout:</b> the watched region and each stall's outline.</td>
    <td align="center"><b>Street view, detected:</b> YOLO boxes each car. Stalls with a car turn red, and the empty stall stays green.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/elevated-outline.webp" alt="Parking lot seen from above: two aisles of parked cars, each with a region and dashed stall outlines"></td>
    <td width="50%"><img src="docs/images/elevated-detected.webp" alt="The same lot after classification: each stall is labeled with its number and a confidence, occupied stalls in red and open stalls in green"></td>
  </tr>
  <tr>
    <td align="center"><b>Elevated, layout:</b> two aisles, each with its own region and stall outlines.</td>
    <td align="center"><b>Elevated, detected:</b> the classifier checks each stall on its own and shows how sure it is.</td>
  </tr>
</table>

## Features

- **Live garage map.** Floor plans of the Cottage Grove and Tropicana garages with every stall colored by status (open or taken) and marked by type (student, staff, ADA, EV, motorcycle, and more).
- **Per-floor view.** Pick a garage and a level to see how many spots are open on each floor.
- **Permit filter.** Pick Student or Staff to see only the stalls you can park in, or All to see every stall.
- **Automatic detection.** Cameras photograph the stalls, and a YOLO vehicle detector decides which ones hold a car.
- **Stable updates.** With detection on the camera device (option C below), a stall only counts as taken if it shows a car in two pictures taken 4 seconds apart, so a car driving past doesn't flip it.

## How it works

```
                        A. backend requests a picture (main design)
 Camera           ◀──────────────────────────────────────  FastAPI backend ◀──▶ ML service
 (security cam,   ── B. camera uploads a picture ────────▶       │            (detector or classifier)
  webcam, Pi...)  ── C. camera device runs the detector ─▶       │
                                                                  ▼
                          Web app (Next.js) ◀── live stall data ── Supabase (Postgres)
```

1. A **camera** watches a row of parking stalls. It can be any camera that produces still pictures: a security camera, a webcam, or, in our demo, a **Raspberry Pi 5** with a camera module. Pictures can reach the system in one of three ways:
   - **A. Backend requests a picture (main design, planned).** The backend asks each camera for a picture when it needs a fresh reading, so it controls how often each camera is checked. This works with cameras that can't run code themselves, like most security cameras.
   - **B. Camera uploads pictures.** The camera device takes a picture on a timer and sends it to the backend. On a Raspberry Pi, this is `pi/upload_snapshots.py`.
   - **C. Detection on the camera device.** A device with enough computing power runs YOLO itself and sends only the stall results, so pictures never leave the device. On a Raspberry Pi, this is `pi/detect_local.py`.
2. For options A and B, the backend hands the picture to the **ML service**. Each camera has a layout file that outlines its stalls. For a front-facing camera, the service runs a YOLO detector and checks which outlines have a car in them. For an elevated camera, a classifier looks at each stall on its own.
3. The **FastAPI backend** writes the results to the database. Results sent by the device (option C) are only accepted for the stalls that camera is allowed to report on. Option B doesn't have that check yet.
4. **Supabase** stores the sites, garages, floors, and all ~4,400 parking spaces with their current status.
5. The **Next.js web app** reads Supabase and draws each garage floor with live stall colors.

For the class demo, UNLV Parking & Transportation did not allow recording inside the garages, so we show the full pipeline on a tabletop mat with toy cars: the Pi films the mat, the detector marks each stall, and the website updates in real time.

## Repository layout

| Folder | What's inside | Tech |
|---|---|---|
| [`webapp/`](webapp/) | The public website: garage list, floor maps, permit filter | Next.js, React, TypeScript, Tailwind CSS, Leaflet |
| [`api/`](api/) | Backend REST API: reads garages and spaces, accepts updates from cameras | Python, FastAPI, Supabase |
| [`ml/`](ml/) | Vehicle detector, stall classifier, inference service, setup GUI for drawing stall outlines (port 8000 by default, so give it `--port` if the backend is running), and training scripts | Python, PyTorch, Ultralytics YOLO, OpenCV |
| [`pi/`](pi/) | Scripts that run on the Raspberry Pi: camera capture, uploads, live video view | Python, picamera2, systemd |
| [`docs/`](docs/) | Images used in this README | |

`ml/scripts/` also has quick preview scripts for demos. They print vehicle counts without going through the backend or database:

- `pi_upload_to_server.py` sends pictures straight to the ML service, and `deploy_live.sh` starts it after checking that the service is up.
- `pi_local_count.py` runs the detector on the device itself, so no pictures leave it.
- `resource_monitor.py` shows live CPU, memory, GPU, and (on a Pi 5) power use while the model runs.
- `launch_gui.py` opens one window for setting up and starting all of the above, with no command line needed.

Each folder has its own README with setup steps.

## Running it locally

You need Python 3.12, Node.js 20+, and a Supabase project.

**1. ML service** (see [`ml/README.md`](ml/README.md))

```bash
cd ml
pip install -r requirements.txt
python scripts/updateModel.py      # downloads the detector weights
# only needed for elevated cameras:
curl -L -o models/elevated_spot_cls.pt \
  https://github.com/EthanT-young/CS-472-better-parking/releases/download/elevated-finetuned/elevated_spot_cls.pt
python -m parking.serve            # http://127.0.0.1:8001
```

**2. Backend API**

```bash
cd api
# create .env with SUPABASE_URL and SUPABASE_KEY (the secret key; server only)
uv run fastapi dev src/api/app.py  # http://127.0.0.1:8000, docs at /docs
```

**3. Web app** (see [`webapp/README.md`](webapp/README.md))

```bash
cd webapp
npm install
# create .env.local with NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
npm run dev                        # http://localhost:3000
```

Without the Supabase variables, the web app falls back to a simulated feed so you can still explore the UI.

**4. Camera (optional)**: see [`pi/README.md`](pi/README.md) to set up a Raspberry Pi.

## API overview

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/sites`, `/lots`, `/sites/{id}/lots` | List campuses and garages |
| `GET` | `/lots/{id}/floors` | Floors in a garage |
| `GET` | `/lots/{id}/spaces`, `/floors/{id}/spaces` | Spaces and their status |
| `POST` | `/spaces` | A camera reports which stalls are occupied (needs a device token) |
| `POST` | `/camera/{id}/predict` | A camera sends a frame; the API runs the detector and saves the result (needs a device token) |

## Team

- Victor Sarmiento
- Ethan Young
- Jacob Minnich
- Ethan Zhou
- Owen Yu
- Victor Lopez-Estrada
- Diego Garcia
