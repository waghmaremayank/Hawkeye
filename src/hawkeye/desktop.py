"""Native PySide6 desktop workspace reusing Hawkeye's existing core pipeline."""
import asyncio
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import cv2
from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from hawkeye import store
from hawkeye.frigate import Frigate
from hawkeye.models import weights_ready
from hawkeye.pipeline import Processor
from hawkeye.settings import DATA, DETECTION_FPS, MAX_BYTES, ROOT, AppError

TRACK_COLORS = ["#88e8c2", "#acd0ff", "#f6cc89", "#dfaefc", "#ffb6b1"]
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".webm", ".mkv"}

STYLESHEET = """
QMainWindow, QDialog, QWidget#root { background: #0d1216; color: #ecf1f2; font-family: "Segoe UI"; font-size: 13px; }
QLabel { color: #ecf1f2; background: transparent; }
QLabel[muted="true"] { color: #a1adb5; }
QLabel[eyebrow="true"] { color: #88e8c2; font-size: 10px; font-weight: 600; letter-spacing: 1px; }
QLabel[section="true"] { color: #a1adb5; font-size: 10px; font-weight: 600; letter-spacing: 1px; }
QLabel[badge="true"] { color: #88e8c2; background: #13231e; border: 1px solid #40534e; border-radius: 4px; padding: 4px 8px; font-size: 10px; font-weight: 600; }
QLabel[subtleBadge="true"] { color: #a1adb5; border: 1px solid #29343c; border-radius: 4px; padding: 2px 6px; font-size: 9px; font-weight: 600; }
QLabel[count="true"] { color: #a1adb5; border: 1px solid #29343c; border-radius: 5px; padding: 2px 7px; font-size: 11px; }
QLabel[notice="true"] { background: #2b231a; color: #f5d3a5; border: 1px solid #715538; border-radius: 7px; padding: 10px 14px; font-size: 12px; }
QLabel[warning="true"] { color: #f4ca89; font-size: 11px; }
QFrame#topbar { background: #11181d; border-bottom: 1px solid #29343c; }
QFrame#library { background: #10171c; border-right: 1px solid #29343c; }
QFrame#panel, QFrame#toolbar { background: #141b20; border: 1px solid #29343c; border-radius: 8px; }
QFrame#processing { background: #15261f; border: 1px solid #3d564e; border-radius: 8px; }
QFrame#empty { background: #141b20; border: 1px dashed #34454f; border-radius: 12px; }
QFrame#eventRow { background: transparent; border-top: 1px solid #29343c; }
QPushButton { background: #192228; color: #ecf1f2; border: 1px solid #29343c; border-radius: 7px; padding: 8px 14px; font-weight: 600; font-size: 12px; }
QPushButton:hover { background: #233039; }
QPushButton:disabled { color: #6c7a84; }
QPushButton[primary="true"] { background: #88e8c2; color: #10271e; border-color: #88e8c2; }
QPushButton[primary="true"]:hover { background: #b0f5d9; }
QPushButton[link="true"] { background: transparent; border: none; color: #88e8c2; padding: 4px 0; text-align: left; font-size: 11px; }
QPushButton[link="true"]:hover { color: #c4ffe7; }
QPushButton[card="true"] { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 10px; text-align: left; font-weight: 500; }
QPushButton[card="true"]:hover { background: #192228; }
QPushButton[card="true"][selected="true"] { background: #1b2d2a; border-color: #36594c; }
QPushButton[track="true"] { background: #192228; border: 1px solid #29343c; border-radius: 6px; padding: 10px; text-align: left; font-weight: 500; }
QPushButton[track="true"]:hover { border-color: #567163; }
QPushButton[track="true"][selected="true"] { background: #19342b; border-color: #88e8c2; }
QComboBox { background: #192228; color: #ecf1f2; border: 1px solid #3a4851; border-radius: 5px; padding: 6px 10px; }
QComboBox QAbstractItemView { background: #192228; color: #ecf1f2; selection-background-color: #19342b; }
QProgressBar { background: #293c34; border: none; border-radius: 3px; height: 6px; text-align: center; }
QProgressBar::chunk { background: #88e8c2; border-radius: 3px; }
QSlider::groove:horizontal { background: #29343c; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #88e8c2; border-radius: 2px; }
QSlider::handle:horizontal { background: #88e8c2; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }
QCheckBox { color: #a1adb5; spacing: 6px; font-size: 11px; }
QScrollArea { background: transparent; border: none; }
QWidget#scrollBody { background: transparent; }
QLabel#actionChip { border: 1px solid #29343c; border-radius: 5px; padding: 6px 10px; font-size: 11px; background: #192228; }
"""


def fmt_time(seconds):
    value = float(seconds) if seconds and seconds > 0 else 0.0
    return f"{int(value // 60):02d}:{int(value % 60):02d}.{int(value * 10) % 10}"


def sample_at(result, timestamp):
    samples = result.get("samples", []) if result else []
    if not samples:
        return None
    low, high, found = 0, len(samples) - 1, -1
    while low <= high:
        mid = (low + high) >> 1
        if samples[mid]["time"] <= timestamp + 0.001:
            found, low = mid, mid + 1
        else:
            high = mid - 1
    if found < 0 or timestamp - samples[found]["time"] > 0.24:
        return None
    return samples[found]


def reserve_job(name, source):
    if sum(j["status"] in {"uploading", "queued", "processing"} for j in store.all_jobs()) >= 4:
        raise AppError("QUEUE_FULL", "Four clips are already queued. Wait for a clip to finish before adding another.", 429)
    job_id = uuid.uuid4().hex
    folder = DATA / job_id
    folder.mkdir()
    store.create(job_id, name[:160], source)
    return job_id, folder


class Bridge(QObject):
    notice = Signal(str)
    clip_added = Signal(str)
    frigate_events = Signal(list)
    frigate_error = Signal(str)


class VideoCanvas(QWidget):
    """Frame-exact OpenCV silent player with aspect-fitted QPainter box overlay."""

    time_changed = Signal(float)
    playing_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 270)
        self.capture = None
        self.video_path = None
        self.fps = 15.0
        self.frame_count = 0
        self.duration = 0.0
        self.frame_index = -1
        self.current_image = None
        self.playing = False
        self.play_origin_wall = 0.0
        self.play_origin_sec = 0.0
        self.show_boxes = True
        self.result = None
        self.selected_track_id = None
        self.class_filter = "all"
        self.min_score = 0.45
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    def sizeHint(self):
        return QSize(760, 428)

    def current_time(self):
        if self.frame_index < 0 or self.fps <= 0:
            return 0.0
        return min(self.duration, self.frame_index / self.fps)

    def clear_video(self):
        self.pause()
        if self.capture is not None:
            self.capture.release()
            self.capture = None
        self.video_path = None
        self.frame_count = 0
        self.duration = 0.0
        self.frame_index = -1
        self.current_image = None
        self.update()
        self.time_changed.emit(0.0)

    def load_video(self, path: Path, duration: float = 0.0, fps: float = 15.0):
        self.clear_video()
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            cap.release()
            return False
        self.capture = cap
        self.video_path = path
        cap_fps = cap.get(cv2.CAP_PROP_FPS)
        self.fps = cap_fps if cap_fps and cap_fps > 0 else (fps or 15.0)
        self.frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.duration = duration if duration > 0 else (self.frame_count / self.fps if self.frame_count else 0.0)
        self._seek_frame(0)
        return True

    def _decode_frame(self, target_idx: int):
        if self.capture is None:
            return False
        max_idx = max(0, self.frame_count - 1) if self.frame_count else target_idx
        target_idx = max(0, min(target_idx, max_idx))
        if target_idx == self.frame_index and self.current_image is not None:
            return True
        if target_idx != self.frame_index + 1:
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
        ok, frame = self.capture.read()
        if not ok:
            return False
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        self.current_image = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        self.frame_index = target_idx
        return True

    def _seek_frame(self, target_idx: int):
        if self._decode_frame(target_idx):
            self.update()
            self.time_changed.emit(self.current_time())

    def seek(self, seconds: float):
        if self.capture is None or self.fps <= 0:
            return
        clamped = max(0.0, min(seconds, self.duration))
        self.play_origin_wall = time.monotonic()
        self.play_origin_sec = clamped
        self._seek_frame(int(round(clamped * self.fps)))

    def play(self):
        if self.capture is None or self.duration <= 0:
            return
        if self.current_time() >= self.duration - (1.0 / max(self.fps, 1.0)):
            self._seek_frame(0)
        self.playing = True
        self.play_origin_wall = time.monotonic()
        self.play_origin_sec = self.current_time()
        self.timer.start()
        self.playing_changed.emit(True)

    def pause(self):
        if self.playing:
            self.playing = False
            self.timer.stop()
            self.playing_changed.emit(False)

    def toggle_play(self):
        self.pause() if self.playing else self.play()

    def _tick(self):
        if not self.playing or self.capture is None:
            return
        target_sec = self.play_origin_sec + (time.monotonic() - self.play_origin_wall)
        if target_sec >= self.duration:
            self._seek_frame(max(0, self.frame_count - 1))
            self.pause()
            return
        target_idx = int(round(target_sec * self.fps))
        if target_idx != self.frame_index:
            if not self._decode_frame(target_idx):
                self.pause()
                return
            self.update()
            self.time_changed.emit(self.current_time())

    def matches(self, obj):
        return obj["score"] >= self.min_score and (self.class_filter == "all" or obj["label"] == self.class_filter)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#05080a"))
        if self.current_image is None:
            painter.setPen(QColor("#a1adb5"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Preparing your clip…")
            return
        img = self.current_image
        scale = min(self.width() / img.width(), self.height() / img.height())
        draw_w, draw_h = img.width() * scale, img.height() * scale
        ox, oy = (self.width() - draw_w) / 2, (self.height() - draw_h) / 2
        painter.drawImage(QRectF(ox, oy, draw_w, draw_h), img)
        if not self.show_boxes or not self.result:
            return
        sample = sample_at(self.result, self.current_time())
        if not sample:
            return
        font = QFont("Segoe UI", max(9, int(draw_w / 72)))
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()
        for obj in sample.get("objects", []):
            if not self.matches(obj):
                continue
            if self.selected_track_id is not None and obj["track_id"] != self.selected_track_id:
                continue
            x1, y1, x2, y2 = obj["box"]
            color = QColor(TRACK_COLORS[(obj["track_id"] - 1) % len(TRACK_COLORS)])
            rx1, ry1 = ox + x1 * draw_w, oy + y1 * draw_h
            rw, rh = (x2 - x1) * draw_w, (y2 - y1) * draw_h
            painter.setPen(QPen(color, max(2.0, draw_w / 520)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(rx1, ry1, rw, rh))
            text = f"{obj['label']} #{obj['track_id']}  {round(obj['score'] * 100)}%"
            tw, th = fm.horizontalAdvance(text) + 12, fm.height() + 6
            lx = min(rx1, ox + draw_w - tw)
            ly = max(oy, ry1 - th)
            painter.fillRect(QRectF(lx, ly, tw, th), color)
            painter.setPen(QColor("#0c2018"))
            painter.drawText(QRectF(lx + 6, ly, tw - 6, th), Qt.AlignmentFlag.AlignVCenter, text)


class TimelineBar(QWidget):
    seek_requested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.result = None
        self.duration = 0.0
        self.timestamp = 0.0
        self.selected_track_id = None
        self.class_filter = "all"
        self.min_score = 0.45

    def _emit_pos(self, x):
        if self.duration > 0 and self.width() > 0:
            self.seek_requested.emit(max(0.0, min(self.duration, (x / self.width()) * self.duration)))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._emit_pos(event.position().x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_pos(event.position().x())

    def paintEvent(self, event):
        painter = QPainter(self)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#141b20"))
        samples = self.result.get("samples", []) if self.result else []
        if not samples or self.duration <= 0:
            return
        counts = [
            sum(
                1
                for obj in s["objects"]
                if obj["score"] >= self.min_score
                and (self.class_filter == "all" or obj["label"] == self.class_filter)
                and (self.selected_track_id is None or obj["track_id"] == self.selected_track_id)
            )
            for s in samples
        ]
        peak = max(1, *counts)
        bar_w = max(1.5, w / len(samples) - 1)
        for sample, count in zip(samples, counts):
            bh = max(2.0, (count / peak) * 43.0)
            painter.fillRect(
                QRectF((sample["time"] / self.duration) * w, 50 - bh, bar_w, bh),
                QColor("#5caa8b" if count else "#29343c"),
            )
        painter.fillRect(QRectF((self.timestamp / self.duration) * w, 1, 2.0, h - 2), QColor("#e6fff4"))


class FrigateDialog(QDialog):
    import_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Frigate recordings")
        self.resize(560, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)
        eyebrow = QLabel("CONNECTED SOURCE")
        eyebrow.setProperty("eyebrow", True)
        title = QLabel("Frigate recordings")
        title.setStyleSheet("font-size: 22px; font-weight: 500;")
        desc = QLabel("Import a recorded event for local clip analysis.")
        desc.setProperty("muted", True)
        self.status_label = QLabel("Reading your Frigate recordings…")
        self.status_label.setProperty("muted", True)
        self.status_label.setWordWrap(True)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body.setObjectName("scrollBody")
        self.rows_layout = QVBoxLayout(self.body)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.rows_layout.addStretch()
        self.scroll.setWidget(self.body)
        self.refresh_btn = QPushButton("Refresh recordings")
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        layout.addWidget(desc)
        layout.addWidget(self.status_label)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.refresh_btn, alignment=Qt.AlignmentFlag.AlignLeft)

    def set_loading(self):
        self.status_label.setText("Reading your Frigate recordings…")
        self._clear_rows()

    def set_error(self, message: str):
        self.status_label.setText(message)
        self._clear_rows()

    def _clear_rows(self):
        while self.rows_layout.count() > 1:
            item = self.rows_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def set_events(self, events: list):
        self._clear_rows()
        self.status_label.setText(f"{len(events)} recent recordings" if events else "No recorded clips are available.")
        for event in events:
            row = QFrame()
            row.setObjectName("eventRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 12, 0, 12)
            info = QVBoxLayout()
            name = QLabel(f"{event.get('camera') or 'Camera'} · {event.get('label') or 'Event'}")
            name.setStyleSheet("font-weight: 600; font-size: 12px;")
            ts = event.get("start_time")
            when = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "Time unavailable"
            sub = QLabel(when)
            sub.setProperty("muted", True)
            sub.setStyleSheet("font-size: 11px;")
            info.addWidget(name)
            info.addWidget(sub)
            btn = QPushButton("Import clip")
            eid = event["id"]
            btn.clicked.connect(lambda checked=False, event_id=eid: self.import_requested.emit(event_id))
            rl.addLayout(info, 1)
            rl.addWidget(btn)
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)


class HawkeyeWindow(QMainWindow):
    def __init__(self, processor=None, auto_poll=True):
        super().__init__()
        self.setWindowTitle("Hawkeye Fusion · Clip workspace (PySide6)")
        self.resize(1380, 880)
        self.processor = processor if processor is not None else Processor()
        self._owns_processor = processor is None
        self.bridge = Bridge()
        self.bridge.notice.connect(self._set_notice)
        self.bridge.clip_added.connect(self._on_clip_added)
        self.bridge.frigate_events.connect(self._on_frigate_events)
        self.bridge.frigate_error.connect(self._on_frigate_error)

        self.clips = []
        self.selected_id = None
        self.result = None
        self.selected_track_id = None
        self.library_sig = ""
        self.loaded_video_id = None
        self.last_action_idx = -2
        self._ingest_lock = threading.Lock()
        self.frigate_dialog = FrigateDialog(self)
        self.frigate_dialog.refresh_btn.clicked.connect(self._fetch_frigate_events)
        self.frigate_dialog.import_requested.connect(self._import_frigate_event)

        self._build_ui()
        QShortcut(QKeySequence("Space"), self, activated=self._shortcut_toggle_play)
        self._update_health()
        self.refresh()
        if self.clips:
            self.select_clip(self.clips[0]["id"])
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(1500)
        self.poll_timer.timeout.connect(self.refresh)
        if auto_poll:
            self.poll_timer.start()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top bar
        topbar = QFrame()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(64)
        tl = QHBoxLayout(topbar)
        tl.setContentsMargins(24, 0, 24, 0)
        brand = QLabel("HAWKEYE  <span style='color:#a1adb5;font-size:10px;font-weight:500;'>FUSION</span>")
        brand.setStyleSheet("font-size: 16px; font-weight: 700; letter-spacing: 2px;")
        ws = QLabel("CLIP WORKSPACE  0.3 · PYSIDE6")
        ws.setProperty("section", True)
        self.conn_label = QLabel("Checking models…")
        self.conn_label.setProperty("muted", True)
        self.frigate_btn = QPushButton("Frigate recordings ↗")
        self.frigate_btn.clicked.connect(self._open_frigate)
        tl.addWidget(brand)
        tl.addSpacing(32)
        tl.addWidget(ws)
        tl.addStretch()
        tl.addWidget(self.conn_label)
        tl.addSpacing(12)
        tl.addWidget(self.frigate_btn)
        outer.addWidget(topbar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # Left clip library sidebar
        library = QFrame()
        library.setObjectName("library")
        library.setFixedWidth(248)
        ll = QVBoxLayout(library)
        ll.setContentsMargins(18, 22, 18, 18)
        ll.setSpacing(10)
        ws_lbl = QLabel("YOUR WORKSPACE")
        ws_lbl.setProperty("section", True)
        lh = QHBoxLayout()
        clips_h = QLabel("Clips")
        clips_h.setStyleSheet("font-size: 22px; font-weight: 600;")
        self.clip_count_lbl = QLabel("0")
        self.clip_count_lbl.setProperty("count", True)
        lh.addWidget(clips_h)
        lh.addStretch()
        lh.addWidget(self.clip_count_lbl)
        self.import_btn = QPushButton("＋ Import clip")
        self.import_btn.setProperty("primary", True)
        self.import_btn.clicked.connect(self._choose_file)
        limit_hint = QLabel("Up to 3 min · 150 MB per clip")
        limit_hint.setProperty("muted", True)
        limit_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        limit_hint.setStyleSheet("font-size: 10px;")

        lib_scroll = QScrollArea()
        lib_scroll.setWidgetResizable(True)
        lib_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lib_body = QWidget()
        lib_body.setObjectName("scrollBody")
        self.clip_list_layout = QVBoxLayout(lib_body)
        self.clip_list_layout.setContentsMargins(0, 0, 0, 0)
        self.clip_list_layout.setSpacing(6)
        self.clip_list_layout.addStretch()
        lib_scroll.setWidget(lib_body)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #29343c;")
        loc_lbl = QLabel("LOCAL PROCESSING")
        loc_lbl.setProperty("section", True)
        loc_desc = QLabel("Your clips and model results stay on this computer.")
        loc_desc.setProperty("muted", True)
        loc_desc.setWordWrap(True)
        loc_desc.setStyleSheet("font-size: 11px;")
        self.example_btn = QPushButton("Try the example clip →")
        self.example_btn.setProperty("link", True)
        self.example_btn.clicked.connect(self._run_example)
        ll.addWidget(ws_lbl)
        ll.addLayout(lh)
        ll.addWidget(self.import_btn)
        ll.addWidget(limit_hint)
        ll.addWidget(lib_scroll, 1)
        ll.addWidget(sep)
        ll.addWidget(loc_lbl)
        ll.addWidget(loc_desc)
        ll.addWidget(self.example_btn)
        body.addWidget(library)

        # Main content area
        main_scroll = QScrollArea()
        main_scroll.setWidgetResizable(True)
        main_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        main = QWidget()
        main.setObjectName("scrollBody")
        ml = QVBoxLayout(main)
        ml.setContentsMargins(28, 24, 28, 24)
        ml.setSpacing(14)

        head = QHBoxLayout()
        hleft = QVBoxLayout()
        eyebrow = QLabel("OBSERVE / REVIEW")
        eyebrow.setProperty("eyebrow", True)
        self.title_lbl = QLabel("See the detail. Follow the movement.")
        self.title_lbl.setStyleSheet("font-size: 24px; font-weight: 550;")
        self.title_lbl.setWordWrap(True)
        self.subtitle_lbl = QLabel("Import a clip to detect objects and review their tracks.")
        self.subtitle_lbl.setProperty("muted", True)
        hleft.addWidget(eyebrow)
        hleft.addWidget(self.title_lbl)
        hleft.addWidget(self.subtitle_lbl)
        self.source_badge = QLabel("LOCAL REPLAY")
        self.source_badge.setProperty("badge", True)
        head.addLayout(hleft, 1)
        head.addWidget(self.source_badge, alignment=Qt.AlignmentFlag.AlignTop)
        ml.addLayout(head)

        self.notice_lbl = QLabel("")
        self.notice_lbl.setProperty("notice", True)
        self.notice_lbl.setWordWrap(True)
        self.notice_lbl.hide()
        ml.addWidget(self.notice_lbl)

        self.stack = QStackedWidget()
        ml.addWidget(self.stack, 1)

        # Page 0: Empty state
        empty = QFrame()
        empty.setObjectName("empty")
        empty.setMinimumHeight(380)
        el = QVBoxLayout(empty)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.setSpacing(12)
        eh = QLabel("A closer look starts with a clip.")
        eh.setStyleSheet("font-size: 19px; font-weight: 500;")
        ep = QLabel("Detect objects, follow temporary tracks, and jump straight to the moments that matter.")
        ep.setProperty("muted", True)
        empty_btn = QPushButton("Choose a video ↑")
        empty_btn.setProperty("primary", True)
        empty_btn.clicked.connect(self._choose_file)
        ext_hint = QLabel("MP4, MOV, AVI, MKV, or WebM")
        ext_hint.setProperty("muted", True)
        ext_hint.setStyleSheet("font-size: 11px;")
        el.addWidget(eh, alignment=Qt.AlignmentFlag.AlignCenter)
        el.addWidget(ep, alignment=Qt.AlignmentFlag.AlignCenter)
        el.addWidget(empty_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        el.addWidget(ext_hint, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(empty)

        # Page 1: Review workspace
        review = QWidget()
        rv = QVBoxLayout(review)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(14)

        self.proc_box = QFrame()
        self.proc_box.setObjectName("processing")
        pl = QVBoxLayout(self.proc_box)
        ptop = QHBoxLayout()
        self.proc_stage_lbl = QLabel("Queued")
        self.proc_pct_lbl = QLabel("0%")
        self.proc_pct_lbl.setStyleSheet("font-weight: 700;")
        ptop.addWidget(self.proc_stage_lbl)
        ptop.addStretch()
        ptop.addWidget(self.proc_pct_lbl)
        self.proc_bar = QProgressBar()
        self.proc_bar.setRange(0, 100)
        self.proc_bar.setTextVisible(False)
        self.proc_help_lbl = QLabel("Analysis runs locally. You can keep browsing while it finishes.")
        self.proc_help_lbl.setProperty("muted", True)
        self.proc_help_lbl.setWordWrap(True)
        self.retry_btn = QPushButton("Retry analysis")
        self.retry_btn.clicked.connect(self._retry_selected)
        self.retry_btn.hide()
        pl.addLayout(ptop)
        pl.addWidget(self.proc_bar)
        pl.addWidget(self.proc_help_lbl)
        pl.addWidget(self.retry_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        self.proc_box.hide()
        rv.addWidget(self.proc_box)

        grid = QHBoxLayout()
        grid.setSpacing(18)
        rv.addLayout(grid, 1)

        # Video column
        vcol = QVBoxLayout()
        vcol.setSpacing(10)
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        tbl = QHBoxLayout(toolbar)
        tbl.setContentsMargins(14, 8, 14, 8)
        rec_lbl = QLabel("●  RECORDED CLIP")
        rec_lbl.setStyleSheet("color: #88e8c2; font-size: 10px; font-weight: 600;")
        self.boxes_cb = QCheckBox("Object boxes")
        self.boxes_cb.setChecked(True)
        self.boxes_cb.toggled.connect(self._on_boxes_toggled)
        tbl.addWidget(rec_lbl)
        tbl.addStretch()
        tbl.addWidget(self.boxes_cb)
        vcol.addWidget(toolbar)

        self.video = VideoCanvas()
        self.video.time_changed.connect(self._on_time_changed)
        self.video.playing_changed.connect(lambda p: self.play_btn.setText("Pause" if p else "Play"))
        vcol.addWidget(self.video, 1)

        transport = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.setFixedWidth(74)
        self.play_btn.clicked.connect(self.video.toggle_play)
        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderMoved.connect(self._on_seek_slider)
        self.time_lbl = QLabel("00:00.0 / 00:00.0")
        self.time_lbl.setProperty("muted", True)
        self.time_lbl.setStyleSheet("font-family: Consolas; font-size: 11px;")
        transport.addWidget(self.play_btn)
        transport.addWidget(self.seek_slider, 1)
        transport.addWidget(self.time_lbl)
        vcol.addLayout(transport)

        meta_row = QHBoxLayout()
        self.meta_lbl = QLabel("—")
        self.meta_lbl.setProperty("muted", True)
        self.meta_lbl.setStyleSheet("font-size: 10px;")
        sample_lbl = QLabel(f"Detection sampled at {DETECTION_FPS} fps")
        sample_lbl.setProperty("muted", True)
        sample_lbl.setStyleSheet("font-size: 10px;")
        meta_row.addWidget(self.meta_lbl)
        meta_row.addStretch()
        meta_row.addWidget(sample_lbl)
        vcol.addLayout(meta_row)

        # Timeline panel
        tl_panel = QFrame()
        tl_panel.setObjectName("panel")
        tll = QVBoxLayout(tl_panel)
        tll.setContentsMargins(14, 12, 14, 12)
        tll.addWidget(QLabel("Object timeline"))
        self.timeline = TimelineBar()
        self.timeline.seek_requested.connect(self.video.seek)
        tll.addWidget(self.timeline)
        cap_row = QHBoxLayout()
        cap = QLabel("Each bar shows detected objects at that moment")
        cap.setProperty("muted", True)
        cap.setStyleSheet("font-size: 10px;")
        self.clear_sel_btn = QPushButton("Clear track selection")
        self.clear_sel_btn.setProperty("link", True)
        self.clear_sel_btn.clicked.connect(self._clear_track_selection)
        self.clear_sel_btn.hide()
        cap_row.addWidget(cap)
        cap_row.addStretch()
        cap_row.addWidget(self.clear_sel_btn)
        tll.addLayout(cap_row)
        vcol.addWidget(tl_panel)

        # Scene context panel
        sc_panel = QFrame()
        sc_panel.setObjectName("panel")
        scl = QVBoxLayout(sc_panel)
        scl.setContentsMargins(14, 12, 14, 12)
        sh = QHBoxLayout()
        sh.addWidget(QLabel("Scene context"))
        exp = QLabel("EXPERIMENTAL")
        exp.setProperty("subtleBadge", True)
        sh.addWidget(exp)
        sh.addStretch()
        rn = QLabel("VideoResNet R3D-18")
        rn.setProperty("muted", True)
        rn.setStyleSheet("font-size: 10px;")
        sh.addWidget(rn)
        self.uncertain_lbl = QLabel("No clear scene label. These predictions have low model scores.")
        self.uncertain_lbl.setProperty("warning", True)
        self.uncertain_lbl.hide()
        self.actions_layout = QHBoxLayout()
        self.actions_layout.setSpacing(8)
        self.actions_empty_lbl = QLabel("Scene labels appear after analysis.")
        self.actions_empty_lbl.setProperty("muted", True)
        self.actions_layout.addWidget(self.actions_empty_lbl)
        self.actions_layout.addStretch()
        sc_note = QLabel("General action labels from Kinetics-400. Scores describe model output and do not establish violence, intent, or safety.")
        sc_note.setProperty("muted", True)
        sc_note.setWordWrap(True)
        sc_note.setStyleSheet("font-size: 10px;")
        scl.addLayout(sh)
        scl.addWidget(self.uncertain_lbl)
        scl.addLayout(self.actions_layout)
        scl.addWidget(sc_note)
        vcol.addWidget(sc_panel)
        grid.addLayout(vcol, 1)

        # Right objects panel
        obj_panel = QFrame()
        obj_panel.setObjectName("panel")
        obj_panel.setFixedWidth(262)
        ol = QVBoxLayout(obj_panel)
        ol.setContentsMargins(14, 14, 14, 14)
        ol.setSpacing(8)
        oh = QHBoxLayout()
        oh.addWidget(QLabel("Object tracks"))
        oh.addStretch()
        self.track_count_lbl = QLabel("0")
        self.track_count_lbl.setProperty("count", True)
        oh.addWidget(self.track_count_lbl)
        ohint = QLabel("Select a track to jump to its first appearance.")
        ohint.setProperty("muted", True)
        ohint.setWordWrap(True)
        ohint.setStyleSheet("font-size: 11px;")
        cls_lbl = QLabel("Object class")
        cls_lbl.setProperty("muted", True)
        cls_lbl.setStyleSheet("font-size: 10px;")
        self.class_combo = QComboBox()
        self.class_combo.addItem("All classes", "all")
        self.class_combo.currentIndexChanged.connect(self._on_class_changed)
        cf_row = QHBoxLayout()
        cf_lbl = QLabel("Minimum score")
        cf_lbl.setProperty("muted", True)
        cf_lbl.setStyleSheet("font-size: 10px;")
        self.conf_val_lbl = QLabel("45%")
        self.conf_val_lbl.setProperty("muted", True)
        self.conf_val_lbl.setStyleSheet("font-size: 10px;")
        cf_row.addWidget(cf_lbl)
        cf_row.addStretch()
        cf_row.addWidget(self.conf_val_lbl)
        self.conf_slider = QSlider(Qt.Orientation.Horizontal)
        self.conf_slider.setRange(45, 95)
        self.conf_slider.setSingleStep(5)
        self.conf_slider.setPageStep(5)
        self.conf_slider.setValue(45)
        self.conf_slider.valueChanged.connect(self._on_conf_changed)

        tr_scroll = QScrollArea()
        tr_scroll.setWidgetResizable(True)
        tr_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tr_body = QWidget()
        tr_body.setObjectName("scrollBody")
        self.tracks_layout = QVBoxLayout(tr_body)
        self.tracks_layout.setContentsMargins(0, 0, 0, 0)
        self.tracks_layout.setSpacing(6)
        self.tracks_layout.addStretch()
        tr_scroll.setWidget(tr_body)

        tr_note = QLabel("IDs apply to this clip only. Occlusion or crossing objects can split or switch a track.")
        tr_note.setProperty("muted", True)
        tr_note.setWordWrap(True)
        tr_note.setStyleSheet("font-size: 10px;")
        ol.addLayout(oh)
        ol.addWidget(ohint)
        ol.addWidget(cls_lbl)
        ol.addWidget(self.class_combo)
        ol.addLayout(cf_row)
        ol.addWidget(self.conf_slider)
        ol.addWidget(tr_scroll, 1)
        ol.addWidget(tr_note)
        grid.addWidget(obj_panel)

        self.stack.addWidget(review)
        main_scroll.setWidget(main)
        body.addWidget(main_scroll, 1)

    def _set_notice(self, message: str):
        self.notice_lbl.setText(message)
        self.notice_lbl.setVisible(bool(message))

    def _update_health(self):
        ready = weights_ready()
        self.conn_label.setText("● Models ready · CPU" if ready else "○ Models need setup")
        if not ready:
            self._set_notice("Model weights are missing. Run scripts/setup.ps1 before starting analysis.")

    def _shortcut_toggle_play(self):
        if self.stack.currentIndex() == 1 and not self.frigate_dialog.isVisible():
            self.video.toggle_play()

    def refresh(self):
        try:
            self.clips = store.all_jobs()
            self._render_library()
            if self.selected_id:
                self._render_selected()
        except Exception as exc:
            self._set_notice(str(exc))

    def _clear_layout_before_stretch(self, layout):
        while layout.count() > 1:
            item = layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _render_library(self):
        sig = json.dumps(self.clips, sort_keys=True) + str(self.selected_id)
        if sig == self.library_sig:
            return
        self.library_sig = sig
        self.clip_count_lbl.setText(str(len(self.clips)))
        self._clear_layout_before_stretch(self.clip_list_layout)
        for clip in self.clips:
            btn = QPushButton()
            btn.setProperty("card", True)
            btn.setProperty("selected", clip["id"] == self.selected_id)
            btn.setToolTip(clip["name"])
            sub = f"{fmt_time(clip.get('duration', 0))} · {clip.get('tracks', 0)} tracks" if clip["status"] == "complete" else (
                f"{clip['status']} · {clip.get('progress', 0)}%" if clip["status"] == "processing" else clip["status"]
            )
            title = clip["name"] if len(clip["name"]) <= 24 else clip["name"][:23] + "…"
            btn.setText(f"▷  {title}\n     {sub}")
            cid = clip["id"]
            btn.clicked.connect(lambda checked=False, job_id=cid: self.select_clip(job_id))
            self.clip_list_layout.insertWidget(self.clip_list_layout.count() - 1, btn)

    def select_clip(self, job_id: str):
        self.selected_id = job_id
        self.loaded_video_id = None
        self.result = None
        self.selected_track_id = None
        self.last_action_idx = -2
        self.video.result = None
        self.video.selected_track_id = None
        self.timeline.result = None
        self.timeline.selected_track_id = None
        self.video.clear_video()
        self.class_combo.blockSignals(True)
        self.class_combo.clear()
        self.class_combo.addItem("All classes", "all")
        self.class_combo.blockSignals(False)
        self.video.class_filter = "all"
        self.timeline.class_filter = "all"
        self._set_notice("")
        self._render_tracks()
        self._render_actions(0.0)
        self._render_library()
        self._render_selected()

    def _render_selected(self):
        clip = next((c for c in self.clips if c["id"] == self.selected_id), None)
        if not clip:
            return
        self.stack.setCurrentIndex(1)
        self.title_lbl.setText(clip["name"])
        dur_text = fmt_time(clip["duration"]) if clip.get("duration") else "Preparing media"
        self.subtitle_lbl.setText(f"{clip['source']} · {dur_text}")
        self.source_badge.setText("FRIGATE REPLAY" if clip["source"] == "Frigate recording" else "LOCAL REPLAY")

        done = clip["status"] == "complete"
        failed = clip["status"] == "failed"
        self.proc_box.setVisible(not done)
        self.proc_stage_lbl.setText("Analysis needs attention" if failed else (clip.get("stage") or clip["status"]))
        self.proc_pct_lbl.setText("" if failed else f"{clip.get('progress', 0)}%")
        self.proc_bar.setVisible(not failed)
        self.proc_bar.setValue(int(clip.get("progress", 0)))
        self.proc_help_lbl.setText((clip.get("error") or {}).get("message") or "Analysis runs locally. You can keep browsing while it finishes.")
        self.retry_btn.setVisible(failed)

        playback_path = DATA / clip["id"] / "playback.mp4"
        if clip.get("duration") and playback_path.is_file() and self.loaded_video_id != clip["id"]:
            if self.video.load_video(playback_path, float(clip["duration"]), float(clip.get("fps") or 15.0)):
                self.loaded_video_id = clip["id"]
                self.timeline.duration = float(clip["duration"])
                self.meta_lbl.setText(f"{clip.get('width', '?')} × {clip.get('height', '?')} · {round(clip.get('fps', 15))} fps · Silent playback")

        if done and self.result is None:
            results_path = DATA / clip["id"] / "results.json"
            if results_path.is_file():
                self.result = json.loads(results_path.read_text(encoding="utf-8"))
                self.video.result = self.result
                self.timeline.result = self.result
                labels = sorted({t["label"] for t in self.result.get("tracks", [])})
                self.class_combo.blockSignals(True)
                self.class_combo.clear()
                self.class_combo.addItem("All classes", "all")
                for label in labels:
                    self.class_combo.addItem(label, label)
                self.class_combo.blockSignals(False)
                self._render_tracks()
                self.video.update()
                self.timeline.update()
                self._render_actions(self.video.current_time())

    def _matches(self, obj):
        return obj["score"] >= self.conf_slider.value() / 100 and (
            self.class_combo.currentData() == "all" or obj["label"] == self.class_combo.currentData()
        )

    def _render_tracks(self):
        tracks = [t for t in (self.result or {}).get("tracks", []) if self._matches(t)]
        self.track_count_lbl.setText(str(len(tracks)))
        self.clear_sel_btn.setVisible(self.selected_track_id is not None)
        self._clear_layout_before_stretch(self.tracks_layout)
        if not tracks:
            hint = QLabel("No objects meet this filter. Lower the score or choose another class." if self.result else "Tracks appear after analysis.")
            hint.setProperty("muted", True)
            hint.setWordWrap(True)
            hint.setStyleSheet("font-size: 11px;")
            self.tracks_layout.insertWidget(0, hint)
            return
        for track in tracks:
            btn = QPushButton()
            btn.setProperty("track", True)
            btn.setProperty("selected", track["id"] == self.selected_track_id)
            btn.setText(f"{track['label'].title()}   #{track['id']:02d}\n{fmt_time(track['first'])} – {fmt_time(track['last'])}   {round(track['score'] * 100)}% peak")
            tid = track["id"]
            first = float(track["first"])
            btn.clicked.connect(lambda checked=False, track_id=tid, t0=first: self._select_track(track_id, t0))
            self.tracks_layout.insertWidget(self.tracks_layout.count() - 1, btn)

    def _select_track(self, track_id: int, first_sec: float):
        self.selected_track_id = track_id
        self.video.selected_track_id = track_id
        self.timeline.selected_track_id = track_id
        self.video.seek(first_sec)
        self._render_tracks()
        self.video.update()
        self.timeline.update()

    def _clear_track_selection(self):
        self.selected_track_id = None
        self.video.selected_track_id = None
        self.timeline.selected_track_id = None
        self._render_tracks()
        self.video.update()
        self.timeline.update()

    def _on_boxes_toggled(self, checked: bool):
        self.video.show_boxes = checked
        self.video.update()

    def _on_class_changed(self):
        val = self.class_combo.currentData() or "all"
        self.selected_track_id = None
        self.video.class_filter = val
        self.timeline.class_filter = val
        self.video.selected_track_id = None
        self.timeline.selected_track_id = None
        self._render_tracks()
        self.video.update()
        self.timeline.update()

    def _on_conf_changed(self, value: int):
        snapped = round(value / 5) * 5
        if snapped != value:
            self.conf_slider.setValue(snapped)
            return
        self.conf_val_lbl.setText(f"{value}%")
        self.video.min_score = value / 100
        self.timeline.min_score = value / 100
        self._render_tracks()
        self.video.update()
        self.timeline.update()

    def _on_seek_slider(self, pos: int):
        if self.video.duration > 0:
            self.video.seek((pos / 1000.0) * self.video.duration)

    def _on_time_changed(self, timestamp: float):
        self.time_lbl.setText(f"{fmt_time(timestamp)} / {fmt_time(self.video.duration)}")
        if self.video.duration > 0 and not self.seek_slider.isSliderDown():
            self.seek_slider.blockSignals(True)
            self.seek_slider.setValue(int(round((timestamp / self.video.duration) * 1000)))
            self.seek_slider.blockSignals(False)
        self.timeline.timestamp = timestamp
        self.timeline.update()
        self._render_actions(timestamp)

    def _render_actions(self, timestamp: float):
        actions = (self.result or {}).get("actions", [])
        idx = next((i for i, a in enumerate(actions) if a["start"] <= timestamp < a["end"]), -1)
        if idx == self.last_action_idx:
            return
        self.last_action_idx = idx
        while self.actions_layout.count() > 1:
            item = self.actions_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        preds = actions[idx]["predictions"] if idx >= 0 else []
        self.uncertain_lbl.setVisible(bool(preds and preds[0]["score"] < 0.3))
        if not preds:
            lbl = QLabel("No full model window at this point in the clip." if self.result else "Scene labels appear after analysis.")
            lbl.setProperty("muted", True)
            self.actions_layout.insertWidget(0, lbl)
            return
        for p in preds:
            chip = QLabel(f"{p['label']}   {round(p['score'] * 100)}%")
            chip.setObjectName("actionChip")
            self.actions_layout.insertWidget(self.actions_layout.count() - 1, chip)

    def _enqueue_file_async(self, src_path: Path, display_name: str, source_label: str):
        def worker():
            job_id = None
            folder = None
            try:
                if src_path.suffix.lower() not in VIDEO_EXTS:
                    raise AppError("FILE_TYPE", "Choose an MP4, MOV, AVI, MKV, or WebM clip.")
                if not src_path.is_file():
                    raise AppError("FILE_MISSING", "The selected clip could not be found.")
                with self._ingest_lock:
                    job_id, folder = reserve_job(display_name, source_label)
                total = 0
                with src_path.open("rb") as inp, (folder / "source").open("wb") as out:
                    while chunk := inp.read(1024 * 1024):
                        total += len(chunk)
                        if total > MAX_BYTES:
                            raise AppError("UPLOAD_LIMIT", "Choose a clip smaller than 150 MB.", 413)
                        out.write(chunk)
                if total == 0:
                    raise AppError("EMPTY_UPLOAD", "The file is empty. Choose a video clip.")
                store.update(job_id, status="queued", stage="Queued")
                self.processor.submit(job_id)
                self.bridge.clip_added.emit(job_id)
            except Exception as exc:
                if job_id and folder:
                    (folder / "source").unlink(missing_ok=True)
                    store.update(job_id, status="failed", error={"code": getattr(exc, "code", "UPLOAD_FAILED"), "message": str(exc)})
                self.bridge.notice.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _choose_file(self):
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Import video clip", "", "Videos (*.mp4 *.mov *.avi *.mkv *.webm);;All files (*)"
        )
        if path_str:
            p = Path(path_str)
            self._enqueue_file_async(p, p.name, "Uploaded clip")

    def _run_example(self):
        path = ROOT / "data/raw/example.mp4"
        if not path.is_file():
            self._set_notice("The local example is unavailable. Upload your own authorized clip.")
            return
        self._enqueue_file_async(path, "Bus interior · example", "User-provided dataset clip")

    def _retry_selected(self):
        if not self.selected_id:
            return
        try:
            job = store.get(self.selected_id)
            if job["status"] != "failed":
                return
            if not (DATA / self.selected_id / "source").is_file():
                raise AppError("SOURCE_MISSING", "Upload the source clip again.", 409)
            if sum(j["status"] in {"queued", "processing"} for j in store.all_jobs()) >= 4:
                raise AppError("QUEUE_FULL", "Wait for a queued clip to finish, then retry.", 429)
            store.update(self.selected_id, status="queued", stage="Queued")
            self.processor.submit(self.selected_id)
            self.refresh()
        except Exception as exc:
            self._set_notice(str(exc))

    def _on_clip_added(self, job_id: str):
        self.refresh()
        self.select_clip(job_id)

    def _open_frigate(self):
        self.frigate_dialog.show()
        self.frigate_dialog.raise_()
        self._fetch_frigate_events()

    def _fetch_frigate_events(self):
        self.frigate_dialog.set_loading()

        def worker():
            try:
                events = asyncio.run(Frigate().events())
                self.bridge.frigate_events.emit(events)
            except Exception as exc:
                self.bridge.frigate_error.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_frigate_events(self, events: list):
        self.frigate_dialog.set_events(events)

    def _on_frigate_error(self, message: str):
        self.frigate_dialog.set_error(message)

    def _import_frigate_event(self, event_id: str):
        self.frigate_dialog.close()
        self._set_notice(f"Importing Frigate event {event_id}…")

        def worker():
            job_id = None
            folder = None
            try:
                with self._ingest_lock:
                    job_id, folder = reserve_job(f"Frigate · {event_id}", "Frigate recording")
                asyncio.run(Frigate().download(event_id, folder / "source"))
                store.update(job_id, status="queued", stage="Queued")
                self.processor.submit(job_id)
                self.bridge.clip_added.emit(job_id)
            except Exception as exc:
                if job_id and folder:
                    (folder / "source").unlink(missing_ok=True)
                    store.update(job_id, status="failed", error={"code": "FRIGATE_IMPORT_FAILED", "message": str(exc)})
                self.bridge.notice.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def closeEvent(self, event):
        self.poll_timer.stop()
        self.video.clear_video()
        if self._owns_processor:
            self.processor.close()
        super().closeEvent(event)


def main():
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    store.init()
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    window = HawkeyeWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
