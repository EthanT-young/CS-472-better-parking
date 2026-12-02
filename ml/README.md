# Parking Detection Inference Guide

This guide explains how to use the `ParkingDetector` class for vehicle detection in parking garage images.

## Setup

Tested with Python 3.12.

```bash
# 1. Create and activate a Python 3.12 environment
conda create -n parking python=3.12 -y
conda activate parking

# 2. Install the dependencies
cd ml/
pip install -r requirements.txt

# 3. Download the detector weights to models/parking_detector.pt
python scripts/updateModel.py
```

If you have an NVIDIA GPU, install a CUDA build of torch from pytorch.org before step 2. Without a GPU the code still runs on the CPU, only more slowly.

Elevated cameras also need the classifier weights. They are published on the `elevated-finetuned` GitHub release. From the `ml/` folder, run:

```bash
curl -L -o models/elevated_spot_cls.pt \
  https://github.com/EthanT-young/CS-472-better-parking/releases/download/elevated-finetuned/elevated_spot_cls.pt
```

The file's SHA-256 starts with `cdbba92d65da`. The service reports this value in `/health` and in elevated responses, so you can confirm you have the right file.

## Project layout

Run every command from the `ml/` folder. The code is split into three packages, and the data folders sit alongside them:

```
ml/
  parking/             Service, setup GUI, detector, classifier, and camera layout code
    serve.py           HTTP inference service (python -m parking.serve)
    gui.py             Setup GUI server (python -m parking.gui)
    web/               The setup GUI page
    camera_config.py   Reads and writes camera layout files, and scales them to each frame
    camera_inference.py  Front and elevated camera results, shared by the service and the GUI
    elevated.py        Stall classifier for elevated cameras
    predict.py         Vehicle detector (ParkingDetector) and its command-line tool
    spot_crops.py      Cuts a stall out of a frame for the classifier
    paths.py           Defines the folders below, so no other file computes them
  training/            Training and evaluation for the vehicle detector
    train.py           Fine-tunes the detector (python -m training.train)
    test.py            Evaluates the detector on a dataset YAML (python -m training.test)
  scripts/
    updateModel.py     Downloads the detector weights from GitHub Releases
  models/              Weights files. Not in git. See Setup.
  cameras/             One layout file per camera. Example layouts are in git.
  datasets/            Data for training and testing. Not in git.
  runs/                Output from training and evaluation. Not in git.
  requirements.txt     Python packages for the project
```

The service and the GUI need `models/` and `cameras/`. Training needs `datasets/` and writes to `runs/`. You can ignore `training/` and `datasets/` if you only run the service.

## Quick Start

### Inference Service

The backend should call this service for each camera snapshot. The service loads the model once and keeps it in memory, so each snapshot takes milliseconds instead of the seconds needed to start Python and load the model.

```bash
cd ml/
python -m parking.serve        # http://127.0.0.1:8001
python -m parking.serve --host 0.0.0.0 --port 8001 --model models/parking_detector.pt   # reachable from other machines
```

- `GET /health` returns the loaded model, the device it runs on (`cuda:0`, `mps` or `cpu`) and the class names. Use it to check the service is up.
- `POST /predict` takes the image as a multipart upload in an `image` field. Optional query parameters: `conf` (default `0.5`), `classes`, repeated for each class ID (default cars, motorcycles, buses and trucks), and `camera_id`. With `camera_id`, the response covers that camera's regions and spots (see below).

```bash
curl -F image=@snapshot.jpg "http://127.0.0.1:8001/predict?conf=0.5&classes=2&classes=7"
```

```json
{
  "count": 1, "width": 1280, "height": 720, "inference_ms": 8.3,
  "detections": [
    {"bbox": [412, 230, 804, 537], "bottom_center": [608, 537], "confidence": 0.91, "class_id": 2, "class_name": "car"}
  ]
}
```

`bbox` and `bottom_center` are pixel coordinates in the uploaded image. `bottom_center` is the middle of the box's bottom edge, roughly where the vehicle meets the ground. Unreadable images return `400`, and images over 20 MB return `413`.

### Running the service with the backend

The backend sends each snapshot to the service over HTTP. Where the two run decides the address and how much network setup you need.

**Both on one machine.** This is the simplest setup. Start the service and keep the default address, which only accepts connections from the same machine:

```bash
cd ml/
python -m parking.serve        # listens on 127.0.0.1:8001
```

The backend calls `http://127.0.0.1:8001`. Don't use `--host 0.0.0.0` here, since that would open the service to the whole network.

Three things to keep in mind on a shared machine:
- The service has no login. Any program on the machine can call it.
- It handles one request at a time, so many cameras sending at once will queue.
- The detector and the classifier both stay loaded on the GPU, so the backend shares GPU memory with the service.

**Backend and service on separate machines.** Start the service listening on the network, and point the backend at the service machine's address:

```bash
cd ml/
python -m parking.serve --host 0.0.0.0 --port 8001
```

From the backend, use `http://<service-machine-ip>:8001`. Then:
- Allow port 8001 through the service machine's firewall, and only from the backend's address.
- Keep the two machines on a private network. Don't expose the port to the internet, because the service has no login.
- Check the connection with `GET /health` from the backend before sending snapshots.

**Either way,** the service must be started from the `ml/` folder, using `python -m parking.serve`. The model and camera files are found from the code's own location, so they load correctly whichever process starts the service.

### Cameras, regions, and spots

Each camera has a file at `ml/cameras/<camera_id>.json`. The GUI's Regions tab writes it, and you can also edit it by hand. It holds:

- `reference_size`: the `[width, height]` of the frame the layout was drawn on. It's used to draw and edit the layout. Frames of any size work, as long as their aspect ratio matches (within 1%). Any other shape is rejected with `400`.
- `view`: `"front"` (the default) or `"elevated"`. A front camera counts vehicles with the detector and checks each spot for overlap. An elevated camera has the spot classifier decide each spot's occupancy. The camera's config sets the view, and a request can only check it. A request that names a different view gets a `400`.
- `detector_imgsz`: optional. The detector runs at the snapshot's own resolution (its longest side, rounded up to a multiple of 32), so nothing is downscaled. Set a number from 128 to 2048 in multiples of 32 to fix the size for this camera instead. Larger sizes are slower but can help on high-resolution cameras. Leave it out or set 0 to match the frame.
- `rois`: optional regions. A vehicle counts only when the middle of its bottom edge is inside a region. With no regions, every vehicle counts.
- `spots`: one four-corner polygon per parking stall. Each spot has an `id`, which should match the stall's ID in the database.
- `occupied_overlap`: how much of a stall a vehicle has to cover before the stall counts as occupied. The default is `0.3`.

Corners are stored as fractions of the frame: `x` runs from 0 at the left edge to 1 at the right, and `y` from 0 at the top to 1 at the bottom. One layout therefore works at any resolution with the same aspect ratio. A 1456×1088 camera and a 1920×1440 camera can share a layout. Every polygon must be convex and inside the frame, and spot IDs must be unique. Files in the older pixel format still load, and the first save rewrites them.

With a `camera_id`, the service returns the count and the spot status, with no detection list. The camera's `view` decides how the frame is read. Elevated cameras need the classifier weights from the Setup section. Each response includes `count_meaning`, which is `vehicles` for a front camera and `occupied_spots` for an elevated camera, plus `view` and `model`.

```bash
curl -F image=@snapshot.jpg "http://127.0.0.1:8001/predict?camera_id=tmc-lot"
```

```json
{
  "count": 6,
  "count_meaning": "vehicles",
  "camera_id": "tmc-lot",
  "view": "front",
  "model": {"name": "parking_detector", "detector_imgsz": 1536},
  "inference_ms": 219.2,
  "occupied": 6,
  "free": 2,
  "unknown": 0,
  "spots": [
    {"spot_id": 1, "occupied": true,  "method": "overlap", "score": 0.992},
    {"spot_id": 2, "occupied": false, "method": "overlap", "score": 0.265}
  ]
}
```

- `count` is the number of vehicles inside the camera's regions for a front camera. For an elevated camera it is the number of occupied spots.
- On a front camera, a spot is occupied when a vehicle covers at least `occupied_overlap` of it. The default is `0.3`.
- `method` is `overlap` for front cameras and `classifier` for elevated cameras.
- `score` is the largest share of the spot covered by one vehicle (front), or the classifier's confidence (elevated).
- `occupied` is `null` when a spot lies outside every region. On an elevated camera, it is also `null` when the classifier's confidence is below 70%. A `null` spot is unknown, so it is not counted in `free`.

Regions and spots are drawn in the Regions tab. Use **Regions** or **Spots** to choose what a drag or click adds. A drag makes a rectangle, and four clicks make an angled shape.

From the backend, send the snapshot bytes directly; there's no need to save them to a file first:

```python
import httpx

async with httpx.AsyncClient(base_url="http://127.0.0.1:8001") as client:
    response = await client.post("/predict", files={"image": ("snapshot.jpg", jpeg_bytes, "image/jpeg")})
    response.raise_for_status()
    result = response.json()   # result["count"], result["detections"]
```

Requests are handled one at a time, since the model can't run several at once. The first request after startup is a little slower than the rest.

### Web GUI (internal testing and training)

```bash
cd ml/
python -m parking.gui          # then open http://127.0.0.1:8000
```

- **Predict**: type or browse to a folder in the sidebar, then click an image (or use the arrow keys) to run the model on it. Detections are drawn over the image, with a dot at the middle of each box's bottom edge labeled with its pixel coordinates in the original image. *Boxes* and *Bottom centers* show or hide each. Change the model, confidence, and vehicle classes in the toolbar. The confidence slider and class checkboxes filter the results instantly without rerunning the model, and results are remembered when you revisit an image. Click *Run* to force a fresh run. *Save annotated* downloads the image with its boxes.
- **Parking spot points**: a spot point is occupied when it is inside one of the detected vehicle boxes shown on screen. Spot statuses follow the selected confidence and classes (and the camera's regions, when a *Camera* is filled in), using the same `check_parking_spots()` function as `parking/predict.py` without running YOLO again. *Spot points* shows or hides the points. These are separate from the camera spots drawn in the Regions tab.
- **Choose coordinates**: the GUI loads `PARKING_SPOTS` from `parking/predict.py`. Set a spot number and enable point placement, then click the image to add or move that spot. Points use the original image's `(x, y)` coordinates, even when the image is scaled to fit the screen. The spot list shows occupied, empty, or unknown (outside the image); points await detection results before receiving a status. These edits are temporary. Copy the displayed `PARKING_SPOTS` snippet into `parking/predict.py` when you have chosen your fixed coordinates, then restart the GUI to load them. Reuse coordinates only with the same camera view and resolution.
- **Train**: same options as `training/train.py`, which fine-tunes `models/parking_detector.pt` and saves weights to `runs/train/<run name>/weights/best.pt`. Output streams into the log, and *Stop* cancels the run.
- **Test**: runs `training/test.py` against a dataset split and shows the mAP results in the log. Pick trained weights from the *Model weights* suggestions after a training run.
- **Regions**: load a camera by ID, pick an image from the Predict tab, and draw its regions and spots. Save each one separately. The Predict tab has a *Camera* field, and when it's filled in, the result line shows the count and the spot status.

Use `--port` to change the port. On WSL, open the URL in your Windows browser as usual. Use `--host 0.0.0.0` only on a trusted network, because the GUI can browse folders on this machine.

### Command Line

```bash
cd ml/
python -m parking.predict --image path/to/garage_image.jpg


```

Prints the vehicle count, then each vehicle's class, confidence, and the bottom center `(x, y)` of its bounding box in pixels (the middle of the box's bottom edge, roughly where the vehicle meets the ground):

```
Vehicles detected: 2
  car 0.91 bottom center (608, 537)
  truck 0.78 bottom center (1520, 1180)
```

### Fixed parking spot coordinates

Edit `PARKING_SPOTS` near the top of `parking/predict.py` to set your measured spot numbers and coordinates. The values below only demonstrate the format:

```python
PARKING_SPOTS: list[ParkingSpot] = [
    ParkingSpot(spot_number=1, coordinate=(1000, 1900)),
    ParkingSpot(spot_number=2, coordinate=(1800, 1900)),
]
```

Coordinates are `(x, y)` pixels in the original image, measured from its top-left corner. Reuse them only for the same camera view and resolution. A spot is occupied when its point is inside any detected vehicle's bounding box (`x1 <= x < x2` and `y1 <= y < y2`), empty when it isn't, and unknown when the coordinate is outside the image. Missed detections or a neighboring vehicle's box can affect occupancy. The detections follow `--conf` and `--classes`, so `--classes 2` only counts cars.

The command line prints each configured spot's status. Add `--visualize` to draw the spot points and numbers over the detection image (red for occupied, green for empty).

```python
import cv2
from parking.predict import ParkingDetector, ParkingSpot, check_parking_spots

detector = ParkingDetector()  # defaults to ml/models/parking_detector.pt
detections = detector.get_detections("garage.jpg")
height, width = cv2.imread("garage.jpg").shape[:2]
image_size = (width, height)  # so points outside the image come back as None
spot = ParkingSpot(spot_number=1, coordinate=(1000, 1900))
print(spot.is_occupied(detections, image_size))  # True, False, or None for an out-of-image point
print(check_parking_spots(detections, image_size))  # checks PARKING_SPOTS without rerunning YOLO

# Alternatively, run inference and check all configured spots in one call:
statuses = detector.get_spot_statuses("garage.jpg")
# [{"spot_number": 1, "coordinate": (1000, 1900), "occupied": True}, ...]
```

### Python Code

```python
from parking.predict import ParkingDetector

detector = ParkingDetector("models/parking_detector.pt")
count = detector.count_vehicles("garage_image.jpg")
print(f"Vehicles detected: {count}")


```

## Environment variables

These variables change which files the tools use. Set them in your shell before starting a command.

| Variable | Used by | Default | What it sets |
|---|---|---|---|
| `PARKING_MODEL` | `python -m parking.serve` | `models/parking_detector.pt` | The detector weights the service loads at startup. The `--model` flag overrides it. |
| `PARKING_ELEVATED_MODEL` | the service and the GUI | `models/elevated_spot_cls.pt` | The classifier weights for elevated cameras. |
| `GITHUB_TOKEN` | `scripts/updateModel.py` | not set | A GitHub access token. Set it if the download fails because GitHub's rate limit was reached. |

A relative path in `PARKING_MODEL` or `PARKING_ELEVATED_MODEL` is resolved from the folder you start the command in. Use an absolute path if you start the service from somewhere else. For example:

```bash
PARKING_MODEL=/srv/parking/models/parking_detector.pt python -m parking.serve --host 0.0.0.0
```

## Command-Line Options

| Option | Description | Default |
| --- | --- | --- |
| `--image` | One or more image files and/or folders of images (required) | - |
| `--model` | Path to model weights file | `models/parking_detector.pt` |
| `--classes` | COCO class IDs to detect (space-separated) | `2 3 5 7` (car, motorcycle, bus, truck) |
| `--conf` | Minimum detection confidence | `0.5` |
| `--batch` | Images per inference batch | `8` |
| `--visualize` | Save an annotated image with bounding boxes | False |
| `--output` | Where to save the visual output (used with `--visualize`): a file for one image, a folder for several | `output.jpg` / `output/` |

Pass all your images in one command rather than running the script once per image. The model loads once and the images run in batches, which is much faster than starting a new process for each image.

### Examples

```bash
# Count all vehicles and print their bottom centers
python -m parking.predict --image garage.jpg

# Detect only cars
python -m parking.predict --image garage.jpg --classes 2

# Detect cars and motorcycles
python -m parking.predict --image garage.jpg --classes 2 3

# Visualize detections and save to output.jpg
python -m parking.predict --image garage.jpg --visualize

# Visualize and save to a custom file
python -m parking.predict --image garage.jpg --visualize --output my_results.jpg

# Count vehicles in several images, or every image in a folder
python -m parking.predict --image a.jpg b.jpg c.jpg
python -m parking.predict --image path/to/garage_images/

# Annotate a whole folder, saving the results into annotated/
python -m parking.predict --image path/to/garage_images/ --visualize --output annotated/


```

## Python API Reference

### ParkingDetector Class

```python
detector = ParkingDetector(
    model_path="models/parking_detector.pt",  # Path to .pt weights file
    vehicle_classes=[2, 3, 5, 7]              # COCO class IDs to detect
)


```

### Methods

#### `count_vehicles(image_path, min_confidence=0.5)`

Count total vehicles in an image.

```python
count = detector.count_vehicles("garage.jpg")
print(f"Vehicles: {count}")  # e.g., "Vehicles: 7"


```

#### `get_detections(image_path, min_confidence=0.5, classes=None)`

Get detailed detection results for each vehicle.

```python
detections = detector.get_detections("garage.jpg")
for det in detections:
    print(f"BBox: {det['bbox']}, Bottom center: {det['bottom_center']}, Confidence: {det['confidence']:.2f}")


```

`image_path` can also be an image already in memory (a NumPy array as returned by `cv2.imread`/`cv2.imdecode`).

Returns list of dicts with keys: `bbox` (`[x1, y1, x2, y2]`), `bottom_center` (`(x, y)`, the middle of the bottom edge of `bbox`: `((x1 + x2) // 2, y2)`), `confidence`, `class_id`, `class_name`. All coordinates are pixels in the original image.

#### `get_bottom_centers(image_path, min_confidence=0.5, classes=None)`

Get just the bottom center `(x, y)` of each vehicle's bounding box, in pixels. This is roughly where the vehicle meets the ground, which is useful for checking which parking spot each vehicle is in.

```python
points = detector.get_bottom_centers("garage.jpg")
print(points)  # e.g., [(608, 537), (1520, 1180)]


```

#### `visualize(image_path, output_path="output.jpg", min_confidence=0.5)`

Run detection and save annotated image with bounding boxes.

```python
detector.visualize("garage.jpg", "annotated_output.jpg")


```

#### `predict_many(image_paths, min_confidence=0.5, batch=8, on_error=None)`

Run detection on multiple images at once instead of calling predict for multiple images in a loop. Each result is an ultralytics Results object.

```python
from parking.predict import ParkingDetector, collect_images

# expands folders into image paths
images = collect_images(["garage_images/"])  
for result in detector.predict_many(images):
    print(f"{result.path}: {len(result.boxes)} vehicles")


```

To get the same detection dicts as `get_detections` (with `bottom_center`), pass each result to `to_detections`:

```python
from parking.predict import to_detections

for result in detector.predict_many(images):
    points = [det["bottom_center"] for det in to_detections(result)]


```

Unreadable or corrupted images raise an error by default. Pass `on_error` to skip them and keep going instead:

```python
def skip(path, error):
    print(f"Skipping {path}: {error}")

for result in detector.predict_many(images, on_error=skip):
    ...


```

The command line skips unreadable images automatically, lists them, and exits with code 1 if any were skipped.

## Vehicle Classes (COCO IDs)

| Class ID | Vehicle Type |
| --- | --- |
| 2 | Car |
| 3 | Motorcycle |
| 5 | Bus |
| 7 | Truck |

To detect only specific types, pass custom classes:

```python
# Cars only
detector = ParkingDetector("models/parking_detector.pt", vehicle_classes=[2])

# Cars and motorcycles
detector = ParkingDetector("models/parking_detector.pt", vehicle_classes=[2, 3])


```

## Calculating Parking Availability

Create the detector once and reuse it. Loading the model is the slow part, so creating a new `ParkingDetector` for every image reloads it each time.

```python
detector = ParkingDetector("models/parking_detector.pt")  # load once

def get_parking_status(detector, image_path, total_spots):
    occupied = detector.count_vehicles(image_path)
    available = max(0, total_spots - occupied)
    
    return {
        "total": total_spots,
        "occupied": occupied,
        "available": available,
        "occupancy_rate": (occupied / total_spots) * 100
    }

for section, spots in [("section_a.jpg", 20), ("section_b.jpg", 35)]:
    status = get_parking_status(detector, section, spots)
    print(f"{section}: {status['available']} of {status['total']} spots available")


```

## Spot classifier (PKLot)

Elevated cameras use a classifier that decides whether each parking space is occupied or empty. It was trained on the PKLot dataset (UFPR04 and UFPR05). The weights are on the `elevated-finetuned` release (see Setup). The training scripts and the PKLot data are not in this repository.

Test accuracy at 128-pixel crops and 10 epochs:

| Model | Mixed split (both lots) | Trained on UFPR04, tested on UFPR05 | Trained on UFPR05, tested on UFPR04 |
|---|---|---|---|
| YOLO11l-cls | 99.90% | 99.44% | 98.64% |
| YOLO11m-cls | 99.91% | 99.31% | 94.68% |
| ResNet-18 | 99.87% | 98.46% | 86.28% |

The mixed split is the easiest case, because the test days come from lots the model saw during training. The cross-lot columns are a better guide for a new camera. YOLO11l-cls was the most accurate in both cross-lot directions, so it is the deployed model.

### Dataset credit and terms

The PKLot dataset is by Paulo Almeida, Luiz S. Oliveira, Eunelson Silva Jr., Alceu Britto Jr., and Alessandro Koerich. The authors allow it to be used for any kind of research, provided the source is acknowledged by citing this paper:

> Almeida, P., Oliveira, L. S., Silva Jr, E., Britto Jr, A., Koerich, A., PKLot – A robust dataset for parking lot classification, Expert Systems with Applications, 42(11):4937-4949, 2015.

The dataset itself is obtained on request from the [UFPR parking-lot database page](http://web.inf.ufpr.br/vri/parking-lot-database). The terms above don't address commercial use, so check with the authors before using the crops or the trained models commercially.

## Troubleshooting

**"Model file not found":** run `python scripts/updateModel.py` first to get the latest model.

**"ModuleNotFoundError: No module named 'ultralytics'":** your Conda environment is not activated. Run `conda activate <your_env_name>`.

**Low detection accuracy:** try lowering `min_confidence` (e.g., 0.3) or check image quality and lighting.
