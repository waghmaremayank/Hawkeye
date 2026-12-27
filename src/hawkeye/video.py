import math
import subprocess
from pathlib import Path

import cv2
import imageio_ffmpeg

from hawkeye.settings import AppError, MAX_SECONDS


def probe(path: Path):
    capture = cv2.VideoCapture(str(path))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        width = capture.get(cv2.CAP_PROP_FRAME_WIDTH)
        height = capture.get(cv2.CAP_PROP_FRAME_HEIGHT)
        if not capture.isOpened() or not all(math.isfinite(v) and v > 0 for v in [fps, count, width, height]):
            raise AppError("INVALID_VIDEO", "This file could not be decoded. Upload an MP4, MOV, AVI, or WebM video.")
        duration = count / fps
        if duration > MAX_SECONDS or max(width, height) > 4096 or fps > 120:
            raise AppError("VIDEO_LIMIT", "Use a clip of 3 minutes or less, at most 4096 pixels per side and 120 fps.")
        if not capture.read()[0]:
            raise AppError("EMPTY_VIDEO", "The video has no readable frames. Try exporting the clip again.")
        return {"duration": round(duration, 3), "fps": fps, "width": int(width), "height": int(height)}
    finally:
        capture.release()


def prepare(source: Path, target: Path):
    probe(source)
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-y", "-i", str(source),
               "-map", "0:v:0", "-an", "-t", str(MAX_SECONDS), "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,fps=15",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
    try:
        result = subprocess.run(command, capture_output=True, timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise AppError("TRANSCODE_FAILED", "Video conversion failed. Try exporting the clip as H.264 MP4.")
    except subprocess.TimeoutExpired as exc:
        raise AppError("TRANSCODE_TIMEOUT", "Conversion exceeded 3 minutes. Retry with a shorter clip.") from exc
    return probe(target)
