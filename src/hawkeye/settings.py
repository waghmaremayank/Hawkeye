import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("HAWKEYE_DATA", ROOT / "data/runtime"))
MODELS = ROOT / "data/models"
os.environ.setdefault("TORCH_HOME", str(MODELS))
MAX_BYTES = 150 * 1024 * 1024
MAX_SECONDS = 180
DETECTION_FPS = 5


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)
