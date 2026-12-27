# Hawkeye Fusion

A local workspace for importing video clips, detecting objects, following temporary object tracks, and reviewing results in a focused dashboard.

The runnable project is in `hawkeye-fusion/The_Project_Main`. The nested `Hawkeye/` Git repository was preserved. The original guide was copied here for context. This milestone implements the requested initial portion of the project, with object tracking and the UI as the main workflow.

## Start on Windows

The environment and model weights have been installed on this machine.

**PySide6 desktop app (native Qt widgets):**

```powershell
.\scripts\start-desktop.ps1
# With local Frigate replay connected:
.\scripts\start-desktop.ps1 -FrigateDemo
```

**Web dashboard (kept alongside the desktop app):**

```powershell
.\scripts\start.ps1
```

Open [the local workspace](http://127.0.0.1:8765). Choose **Import clip**, or **Try the example clip**. Processing is asynchronous. Select an object track to seek to its first appearance, filter classes and scores, or scrub the timeline. The player is silent and displays boxes only where there is a nearby detector observation.

For a fresh checkout, install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run

```powershell
.\scripts\setup.ps1
.\scripts\start-desktop.ps1
```

A `requirements.txt` export (with the PyTorch CPU extra index) is also included for `pip install -r requirements.txt` environments.

Setup installs Python 3.12 dependencies from `uv.lock` and downloads the official SSDLite and R3D-18 weights with their hash checks. Internet access is required for setup. Inference runs locally once the weights are cached. A fresh clone will not contain the user-provided example video, so upload an authorized clip of your own.

Linux users can run `uv sync --locked --python 3.12`, `uv run python -m hawkeye.models --download`, and `uv run uvicorn hawkeye.app:app --host 127.0.0.1 --port 8765`. This path has not been run on Linux here.

## What the models do

- [Torchvision SSDLite320 MobileNetV3](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.detection.ssdlite320_mobilenet_v3_large.html) detects COCO object classes at five sampled frames per second. Display filtering starts at a model score of 0.45.
- A small class-aware IoU tracker assigns temporary IDs within each clip. It can fragment or switch IDs when objects cross, move quickly, or disappear. Track count is not a count of unique people. There is no cross-camera identity matching.
- [VideoResNet R3D-18](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.video.r3d_18.html) produces general Kinetics-400 scene labels from non-overlapping 16-frame windows at 15 fps. These weights have not been adapted to this footage. Labels can be irrelevant or wrong. No violence classifier has been trained or evaluated.
- [Frigate](https://docs.frigate.video/) supplies recorded events and clips through its API. Imported clips use the same local analysis pipeline. Hawkeye does not claim that its temporary track IDs are Frigate object IDs.

## Frigate integration

Configure your authorized Frigate server before starting Hawkeye. The native launcher reads shell environment variables. It does not automatically load `.env` files.

```powershell
$env:HAWKEYE_FRIGATE_URL = 'http://127.0.0.1:5000'
# Set HAWKEYE_FRIGATE_TOKEN privately when the server requires a bearer token.
.\scripts\start.ps1
```

Open **Frigate recordings**, select an event, and import its recorded clip. The adapter uses `GET /api/events?limit=30&has_clip=1` and `GET /api/events/{id}/clip.mp4`. It refuses redirects, uses TLS verification for HTTPS, and enforces a download timeout and size limit. Events containing no usable recording will return an actionable error.

The included optional Frigate service replays only the local example file. It is pinned to version 0.18.4 and binds its unauthenticated internal API to loopback. Do not expose port 5000 on a public interface. Its CPU detector is a demonstration configuration.

```powershell
docker compose --profile frigate-demo up -d frigate
.\scripts\start.ps1 -FrigateDemo
```

This requires a working Docker Desktop Linux engine. The source is a repeating prerecorded clip, even though Frigate presents it as a camera. Recording times are replay wall-clock times. Stop this demonstration with `docker compose stop frigate` when finished to avoid retaining repeated recordings.

To run the app in Docker, prepare model weights first and stop any native server on port 8765, then use `docker compose up --build hawkeye`. To connect that container to the optional Frigate service, set `HAWKEYE_FRIGATE_URL=http://frigate:5000` for the Compose invocation. Container execution has a separate verification status in `reports/evaluation.md`.

## Limits and data handling

Uploads are limited to 150 MB, 3 minutes, 4096 pixels per side, and 120 source fps. Playback is converted to H.264 at 15 fps without audio. One worker processes at most four admitted clips in sequence. A restart marks unfinished jobs as interrupted and offers retry.

Source files, playback copies, SQLite metadata, results, and model weights remain under `data/`. They are excluded from Git. There is no automatic retention cleanup. See `data/README.md` before resetting the library. The included sample is copied from existing user-provided footage and has a provenance manifest. Redistribution rights have not been independently verified.

The server binds to loopback. Browser API calls use an HttpOnly, SameSite session cookie, host validation, and origin checks. This is a local single-user app. It has no multiuser accounts or public deployment support.

## Development and verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests cover track matching, invalid video, session/origin enforcement, queue and upload limits, restart recovery, Frigate contracts with a mock transport, and preparation plus inference orchestration with explicit fake model outputs. The real model/browser check is separate.

With Playwright available, start the app and run `node scripts/check-ui.cjs <path-to-playwright-module>`. On this workstation the installed gstack module was used. It uploads the actual example, waits for model inference, and checks desktop/mobile interaction. Screenshots are in `reports/screenshots/` and the recorded browser result is in `reports/browser-check.json`.

## Project files

| Location | Purpose |
|---|---|
| `src/hawkeye/desktop.py` | Native PySide6 desktop workspace (OpenCV + QPainter player) |
| `src/hawkeye/app.py` | Local HTTP API, session guard, uploads, media, Frigate import |
| `src/hawkeye/pipeline.py` | Single-worker processing and persisted progress |
| `src/hawkeye/models.py` | Official pretrained detector and VideoResNet |
| `src/hawkeye/tracking.py` | Clip-local IoU association |
| `src/hawkeye/frigate.py` | Frigate recorded-event adapter |
| `dashboard/` | Native HTML, CSS, and JavaScript UI with reduced-motion support |
| `scripts/` | Setup, launch, and browser verification |
| `reports/` | Measured evidence and explicit limitations |

The UI uses native browser controls without a frontend build step. All dependencies are locked. Major upstream software licenses include BSD-style licenses for PyTorch/torchvision, MIT for FastAPI and uvicorn, BSD for HTTPX, and Apache-2.0 for OpenCV. Bundled FFmpeg and model/dataset terms remain separate. Verify those terms before redistribution.

OSINT, identity inference, cross-camera tracking, LLM summaries, trained violence detection, and the guide's advanced audit system are outside this milestone.
