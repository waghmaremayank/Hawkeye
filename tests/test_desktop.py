import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from hawkeye import desktop, store


@pytest.fixture(scope="session")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_torch_and_pyside_coexist(qt_app):
    import torch
    import torchvision

    assert torch.__version__ and torchvision.__version__


def test_desktop_window_review_flow_and_filters(qt_app, monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "DATA", tmp_path)
    monkeypatch.setattr(store, "DATA", tmp_path)
    store.init()

    folder = tmp_path / "clip1"
    folder.mkdir()
    clip = folder / "playback.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 15, (320, 180))
    assert writer.isOpened()
    for i in range(15):
        frame = np.full((180, 320, 3), 20, dtype=np.uint8)
        cv2.rectangle(frame, (20 + i * 2, 30), (110 + i * 2, 150), (120, 200, 160), -1)
        writer.write(frame)
    writer.release()

    result = {
        "samples": [
            {
                "time": 0.0,
                "objects": [
                    {"track_id": 1, "label": "person", "score": 0.9, "box": [0.1, 0.1, 0.4, 0.8]},
                    {"track_id": 2, "label": "car", "score": 0.55, "box": [0.5, 0.3, 0.9, 0.8]},
                ],
            },
            {
                "time": 0.4,
                "objects": [
                    {"track_id": 1, "label": "person", "score": 0.92, "box": [0.15, 0.1, 0.45, 0.8]},
                ],
            },
        ],
        "tracks": [
            {"id": 1, "label": "person", "first": 0.0, "last": 0.4, "score": 0.92, "observations": 2},
            {"id": 2, "label": "car", "first": 0.0, "last": 0.0, "score": 0.55, "observations": 1},
        ],
        "actions": [{"start": 0.0, "end": 1.0, "predictions": [{"label": "walking", "score": 0.18}]}],
    }
    (folder / "results.json").write_text(json.dumps(result), encoding="utf-8")
    store.create("clip1", "Synthetic fixture", "Uploaded clip")
    store.update("clip1", status="complete", progress=100, stage="Ready", tracks=2, duration=1.0, fps=15.0, width=320, height=180)

    class DummyProcessor:
        def submit(self, job_id): pass
        def close(self): pass

    win = desktop.HawkeyeWindow(processor=DummyProcessor(), auto_poll=False)
    try:
        assert win.stack.currentIndex() == 1
        assert win.track_count_lbl.text() == "2"
        assert win.video.current_image is not None
        assert not win.uncertain_lbl.isHidden()

        # Render with boxes on vs off must produce different pixels
        win.video.resize(640, 360)
        win.boxes_cb.setChecked(True)
        img_on = win.video.grab().toImage()
        with_boxes = bytes(img_on.constBits())
        win.boxes_cb.setChecked(False)
        img_off = win.video.grab().toImage()
        without_boxes = bytes(img_off.constBits())
        assert with_boxes != without_boxes
        win.boxes_cb.setChecked(True)

        # Confidence filter hides low-score car track
        win.conf_slider.setValue(80)
        assert win.track_count_lbl.text() == "1"
        win.conf_slider.setValue(45)
        assert win.track_count_lbl.text() == "2"

        # Class filter isolates car
        idx = win.class_combo.findData("car")
        assert idx >= 0
        win.class_combo.setCurrentIndex(idx)
        assert win.track_count_lbl.text() == "1"
        win.class_combo.setCurrentIndex(0)

        # Track selection seeks and reveals clear button
        win._select_track(1, 0.4)
        assert win.selected_track_id == 1
        assert abs(win.video.current_time() - 0.4) < 0.1
        assert not win.clear_sel_btn.isHidden()
        win._clear_track_selection()
        assert win.selected_track_id is None

        # Frigate dialog renders events and errors cleanly
        win.frigate_dialog.set_events([{"id": "e1", "camera": "nonviolence_replay", "label": "person", "start_time": 1798385793.0}])
        assert "1 recent recordings" in win.frigate_dialog.status_label.text()
        win.frigate_dialog.set_error("Frigate unavailable")
        assert win.frigate_dialog.status_label.text() == "Frigate unavailable"

        # Timeline emits seek signal on click
        seen = []
        win.timeline.resize(400, 56)
        win.timeline.seek_requested.connect(seen.append)
        win.timeline._emit_pos(200)
        assert seen and abs(seen[0] - 0.5) < 0.05
    finally:
        win.close()
