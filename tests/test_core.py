import asyncio
import json

import cv2
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from hawkeye import app as web, store, pipeline
from hawkeye.frigate import Frigate
from hawkeye.settings import AppError
from hawkeye.tracking import Tracker
from hawkeye.video import probe


def detection(label="person", box=None):
    return {"label": label, "box": box or [0.1, 0.1, 0.4, 0.5], "score": 0.9}


def test_tracking_continuity_class_separation_and_expiry():
    tracker = Tracker()
    first = tracker.update([detection()], 0)[0]
    second = tracker.update([detection(box=[0.12, 0.1, 0.42, 0.5]), detection("car")], 0.2)
    assert second[0]["track_id"] == first["track_id"]
    assert second[1]["track_id"] != first["track_id"]
    assert tracker.update([detection()], 1.2)[0]["track_id"] != first["track_id"]


def test_one_track_cannot_match_two_detections():
    tracker = Tracker()
    tracker.update([detection()], 0)
    result = tracker.update([detection(), detection()], 0.2)
    assert len({obj["track_id"] for obj in result}) == 2


def test_invalid_video(tmp_path):
    path = tmp_path / "bad.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(AppError, match="could not be decoded"):
        probe(path)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    for module in [store, web, pipeline]:
        monkeypatch.setattr(module, "DATA", tmp_path)
    store.init()
    return tmp_path


def test_session_origin_validation_and_queue_limit(monkeypatch, isolated):
    monkeypatch.setattr(pipeline.Processor, "submit", lambda self, job_id: None)
    with TestClient(web.app) as client:
        assert client.get('/api/clips').status_code == 401
        assert client.get('/').status_code == 200
        assert client.get('/api/clips').status_code == 200
        assert client.post('/api/clips', headers={'Origin': 'https://untrusted.example'}).status_code == 403
        response = client.post('/api/clips', headers={'X-Filename': 'bad.txt'}, content=b'123')
        assert response.status_code == 400 and response.json()['code'] == 'FILE_TYPE'
        for _ in range(4):
            assert client.post('/api/clips', headers={'X-Filename': 'a.mp4'}, content=b'pending validation').status_code == 202
        assert client.post('/api/clips', headers={'X-Filename': 'a.mp4'}, content=b'data').status_code == 429
        assert client.get('/api/clips/not-an-id/video').status_code == 404
        assert client.get('/api/clips', headers={'Host': 'attacker.example'}).status_code == 400


def test_oversize_upload_is_removed(monkeypatch, isolated):
    monkeypatch.setattr(web, 'MAX_BYTES', 4)
    with TestClient(web.app) as client:
        client.get('/')
        response = client.post('/api/clips', headers={'X-Filename': 'a.mp4'}, content=b'12345')
        assert response.status_code == 413
        job = store.all_jobs()[0]
        assert job['status'] == 'failed'
        assert not (isolated / job['id'] / 'source').exists()


def test_restart_marks_incomplete_work_failed(isolated):
    store.create('interrupted', 'clip', 'test')
    store.update('interrupted', status='processing')
    store.init()
    assert store.get('interrupted')['error']['code'] == 'INTERRUPTED'


def test_frigate_contract_and_redirect_rejection(monkeypatch, tmp_path):
    monkeypatch.setenv('HAWKEYE_FRIGATE_URL', 'http://frigate.test')
    monkeypatch.setenv('HAWKEYE_FRIGATE_TOKEN', 'fixture-only-token')
    def handler(request):
        assert request.headers['authorization'] == 'Bearer fixture-only-token'
        if request.url.path == '/api/events':
            return httpx.Response(200, json=[{'id': '123-test', 'camera': 'demo', 'label': 'person', 'secret': 'not returned'}])
        assert request.url.path == '/api/events/123-test/clip.mp4'
        return httpx.Response(200, content=b'fixture video bytes')
    source = Frigate(httpx.MockTransport(handler))
    assert asyncio.run(source.events()) == [{'id': '123-test', 'camera': 'demo', 'label': 'person', 'start_time': None, 'end_time': None}]
    target = tmp_path / 'recording'
    asyncio.run(source.download('123-test', target))
    assert target.read_bytes() == b'fixture video bytes'
    with pytest.raises(AppError):
        asyncio.run(source.download('../other', target))
    redirected = Frigate(httpx.MockTransport(lambda request: httpx.Response(302, headers={'Location': 'http://elsewhere.test'})))
    with pytest.raises(AppError, match='Could not read Frigate'):
        asyncio.run(redirected.events())


def test_frigate_missing_configuration(monkeypatch):
    monkeypatch.delenv('HAWKEYE_FRIGATE_URL', raising=False)
    with pytest.raises(AppError, match='Set HAWKEYE_FRIGATE_URL'):
        asyncio.run(Frigate().events())


def test_pipeline_prepares_playback_and_ordered_results(isolated):
    folder = isolated / 'fixture'
    folder.mkdir()
    clip = folder / 'fixture.avi'
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*'MJPG'), 15, (160, 96))
    assert writer.isOpened()
    for index in range(30):
        frame = np.zeros((96, 160, 3), dtype=np.uint8)
        cv2.rectangle(frame, (index + 5, 20), (index + 30, 70), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    clip.replace(folder / 'source')
    store.create('fixture', 'synthetic', 'test')
    class FakeModels:
        def load(self): pass
        def detect(self, rgb): return [detection()]
        def classify(self, frames): return [{'label': 'fixture only', 'score': 1.0}]
    processor = pipeline.Processor()
    processor.models = FakeModels()
    processor.process('fixture')
    processor.close()
    job = store.get('fixture')
    assert job['status'] == 'complete', job.get('error')
    result = json.loads((folder / 'results.json').read_text())
    timestamps = [sample['time'] for sample in result['samples']]
    assert timestamps == sorted(set(timestamps)) and len(timestamps) == 10
    assert len(result['tracks']) == 1
    assert len(result['actions']) == 1
    assert (folder / 'playback.mp4').is_file()
