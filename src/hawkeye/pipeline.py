import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import cv2

from hawkeye import store
from hawkeye.models import Models
from hawkeye.settings import DATA, DETECTION_FPS, MAX_SECONDS, AppError
from hawkeye.tracking import Tracker
from hawkeye.video import prepare, probe

logger = logging.getLogger("hawkeye")


class Processor:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hawkeye")
        self.models = Models()

    def submit(self, job_id):
        self.pool.submit(self.process, job_id)

    def process(self, job_id):
        folder = DATA / job_id
        capture = None
        started = time.monotonic()
        try:
            store.update(job_id, status="processing", progress=0, error=None, stage="Preparing playback")
            video = folder / "playback.mp4"
            if not video.exists():
                temporary_video = folder / "prepared.mp4"
                prepare(folder / "source", temporary_video)
                temporary_video.replace(video)
            store.update(job_id, **probe(video))
            metadata = store.get(job_id)
            store.update(job_id, stage="Loading models")
            self.models.load()
            capture = cv2.VideoCapture(str(video))
            tracker = Tracker()
            samples, actions, tracks, window = [], [], {}, []
            index, next_detection, last_progress = 0, 0.0, -1
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                timestamp = index / metadata["fps"]
                if timestamp > MAX_SECONDS:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                if timestamp + 0.0001 >= next_detection:
                    scale = min(1, 960 / rgb.shape[1])
                    detect_frame = cv2.resize(rgb, (round(rgb.shape[1] * scale), round(rgb.shape[0] * scale))) if scale < 1 else rgb
                    detections = tracker.update(self.models.detect(detect_frame), timestamp)
                    samples.append({"time": round(timestamp, 4), "objects": detections})
                    for obj in detections:
                        key = str(obj["track_id"])
                        entry = tracks.setdefault(key, {"id": obj["track_id"], "label": obj["label"], "first": timestamp, "last": timestamp, "score": 0, "observations": 0})
                        entry.update(last=timestamp, score=max(entry["score"], obj["score"]), observations=entry["observations"] + 1)
                    next_detection += 1 / DETECTION_FPS
                window.append(cv2.resize(rgb, (256, 144)))
                if len(window) == 16:
                    actions.append({"start": round((index - 15) / metadata["fps"], 4), "end": round((index + 1) / metadata["fps"], 4), "predictions": self.models.classify(window)})
                    window = []
                progress = min(99, int(timestamp / metadata["duration"] * 100))
                if progress != last_progress:
                    store.update(job_id, progress=progress, stage="Detecting objects and classifying scenes", tracks=len(tracks))
                    last_progress = progress
                index += 1
            if index < max(1, int(metadata["duration"] * metadata["fps"]) - 2):
                raise AppError("DECODE_GAP", "The prepared video ended unexpectedly. Re-export the source clip and upload again.")
            result = {"samples": samples, "tracks": list(tracks.values()), "actions": actions,
                      "detection_fps": DETECTION_FPS, "detector": "SSDLite320 MobileNetV3 / COCO", "classifier": "VideoResNet R3D-18 / Kinetics-400",
                      "tracking": "Class-aware IoU, clip-local IDs", "coverage_end": round(index / metadata["fps"], 4)}
            temporary = folder / "results.tmp"
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(folder / "results.json")
            store.update(job_id, status="complete", progress=100, stage="Ready", tracks=len(tracks), processing_seconds=round(time.monotonic() - started, 2))
        except Exception as exc:
            error = {"code": exc.code, "message": exc.message} if isinstance(exc, AppError) else {
                "code": "PROCESSING_FAILED", "message": "Processing failed. Check the local server log using this clip ID, then retry analysis."}
            if not isinstance(exc, AppError):
                logger.exception("Processing failed for clip %s", job_id)
            store.update(job_id, status="failed", error=error, stage="Needs attention")
        finally:
            if capture:
                capture.release()

    def close(self):
        self.pool.shutdown(wait=True)
