# Verification record

Observed on this Windows workstation during implementation. These are functional checks and single-clip timing observations, not accuracy benchmarks.

## Local application

- Nine pytest checks passed. They cover IoU association, class separation, one-to-one matching, expiry, invalid video, browser session/origin checks, queue/upload limits, restart handling, Frigate contracts, and orchestration with fake models.
- The test run emitted a Starlette TestClient/httpx deprecation warning and a pytest cache permission warning. Neither caused a failing assertion.
- The real browser flow uploaded the existing 1.6-second example, ran both downloaded pretrained models, and returned five temporary tracks. Processing took 6.88 seconds on the first observed run and 8.38 seconds during the second check while Docker was downloading in parallel. These timings include local preparation and inference and do not measure human onboarding time.
- The browser check passed actual video loading, visible overlays, track selection, seek, overlay toggling, confidence filtering, unavailable-Frigate messaging, keyboard dialog dismissal, mobile width, and reduced-motion mode. No JavaScript errors were captured.
- Desktop and mobile screenshots were visually inspected. Results and screenshots are under `reports/`.

## Docker and Frigate runtime

- Added `enabled: true` under `cameras.example_replay.detect` in `configs/frigate.yml` so a clean container start enables detection immediately (previously `detection_enabled` came up `false` in `/api/stats` and returned `[]` events).
- Recreated `the_project_main-frigate-1` (`ghcr.io/blakeblackshear/frigate:0.18.4`, API `0.18.4-e078001`); confirmed `/api/stats` reported `detection_enabled: true`, `detection_fps: 13.9`, and `connection_quality: excellent`.
- Verified live Hawkeye → Frigate integration against the running launcher (`127.0.0.1:8765`, `frigate_configured: true`, `models_ready: true`): `/api/frigate/events` returned 30 `example_replay` `person` events with `has_clip=1`.
- Imported event `1798385797.86413-xfa21i` via `POST /api/frigate/events/{id}/import` (`202`, job `9178c9244cb24a9c99ff17b27dcd6444`): finished `complete` in 60.08 s on CPU (`18.733 s` clip, 15 fps, `1280x960`, 24 temporary tracks, 94 detection samples, all boxes normalized, playback MP4 `200 video/mp4` at 3,000,915 bytes). Low-confidence irrelevant Kinetics labels remained (`water sliding` 0.09–0.24, `cooking sausages` 0.14), consistent with unadapted R3D-18 weights.
- Headless Playwright check against the Frigate-connected server verified the **Frigate recordings** dialog displayed 30 `Import clip` buttons, selecting the imported clip loaded `24` tracks and `readyState >= 2` video with rendered overlay pixels, and zero console/page errors were raised (`reports/screenshots/desktop-frigate-dialog.png`).
- Re-ran `pytest -q` after the `frigate.yml` change: `9 passed, 2 warnings in 2.79s` (same Starlette deprecation and pytest cache permission warnings).

## Evidence boundaries

No tracking ground truth or class annotations were evaluated. Track count does not establish unique object count. Generic Kinetics action predictions on both the local example and the Frigate replay clip had low scores and included irrelevant labels. The interface labels this uncertainty explicitly.

The app's Linux Docker build (`docker compose up --build hawkeye`) has not been executed. Multiuser access, live camera operation, and production load are outside this milestone.
