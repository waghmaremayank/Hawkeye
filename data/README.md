# Local data

`raw/example.mp4` is a copy of one small video already present in the user's workspace. Its provenance and checksum are in `manifests/example.json`. It is excluded from Git.

`runtime/` contains imported source files, silent H.264 playback copies, detection results, and the SQLite library. `models/` contains official torchvision weights. Both directories are excluded from Git.

Clips are retained until manually removed. Stop Hawkeye before deleting `runtime/` to reset the whole local library. Keep originals elsewhere if needed. The app has no automatic deletion or external media upload.
