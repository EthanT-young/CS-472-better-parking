# Better Parking: Live Parking Availability for UNLV

Finding a spot in a UNLV parking garage often means circling floor after floor. **Better Parking** uses cameras and a computer-vision model to see which stalls are taken, then shows open spots on a live map, so drivers know where to go before they arrive.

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

## Features

- **Live garage map.** Floor plans of the Cottage Grove and Tropicana garages with every stall colored by status (open or taken) and marked by type (student, staff, ADA, EV, motorcycle, and more).
- **Per-floor view.** Pick a garage and a level to see how many spots are open on each floor.
- **Permit filter.** Switch between Student and Staff views to see only the stalls you can park in.
- **Automatic detection.** Cameras photograph the stalls, and a YOLO vehicle detector decides which ones hold a car.
- **Stable updates.** A stall must stay occupied for a few seconds before it counts as taken, so a car driving past does not flip it.

## How it works

```
 Raspberry Pi + camera ──frames──▶ ML service (YOLO) ──occupied / free──▶ FastAPI backend
                                                                              │
                                                                              ▼
                     Web app (Next.js) ◀──────── live stall data ──────── Supabase (Postgres)
```

1. A **Raspberry Pi 5** with a camera captures frames of a row of parking stalls.
2. The **ML service** runs a YOLO detector on each frame. A per-camera layout file outlines each stall, and the service checks which outlines contain a vehicle.
3. The **FastAPI backend** receives the results, checks that the camera is allowed to report on those stalls, and writes them to the database.
4. **Supabase** stores the sites, garages, floors, and all ~4,400 parking spaces with their current status.
5. The **Next.js web app** reads Supabase and draws each garage floor with live stall colors.

For the class demo, UNLV Parking & Transportation did not allow recording inside the garages, so we show the full pipeline on a tabletop mat with toy cars: the Pi films the mat, the detector marks each stall, and the website updates in real time.

## Repository layout

| Folder | What's inside | Tech |
|---|---|---|
| [`webapp/`](webapp/) | The public website: garage list, floor maps, permit filter | Next.js, React, TypeScript, Tailwind CSS, Leaflet |
| [`api/`](api/) | Backend REST API: reads garages and spaces, accepts updates from cameras | Python, FastAPI, Supabase |
| [`ml/`](ml/) | Vehicle detector, inference service, setup GUI for drawing stall outlines, and training scripts | Python, PyTorch, Ultralytics YOLO, OpenCV |
| [`pi/`](pi/) | Scripts that run on the Raspberry Pi: camera capture, uploads, live video view | Python, picamera2, systemd |

Each folder has its own README with setup steps.

## Running it locally

You need Python 3.12, Node.js 20+, and a Supabase project.

**1. ML service** (see [`ml/README.md`](ml/README.md))

```bash
cd ml
pip install -r requirements.txt
python scripts/updateModel.py      # downloads the detector weights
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
