"""[TEST] 동의를 철회한 대기 작업은 검출기를 부르지 않아요."""
from fastapi import BackgroundTasks

from tests.integration.db.test_mt_face_enrollment import (
    client as client, enrolled, revoke, upload,
)


def test_revoked_job_does_not_process_photos(client, monkeypatch):
    from agents.photos import faces
    queued, calls = [], []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
    monkeypatch.setattr(faces, "detect", lambda data: calls.append(len(data)) or [])
    assert upload(client).status_code == 202
    revoke()
    fn, args = queued.pop()
    fn(*args)
    print(f"[TEST] R3 revoked queued job detector_calls={len(calls)} enrollment_remaining={len(enrolled())}")
    assert not enrolled()
    assert calls == []


def test_revocation_while_waiting_for_inference_lock_skips_detector(client, monkeypatch):
    from agents.photos import faces
    from app.core import face_enrollment as rules
    queued, calls = [], []
    monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, fn, *args: queued.append((fn, args)))
    monkeypatch.setattr(faces, "detect", lambda data: calls.append(len(data)) or [])
    assert upload(client).status_code == 202

    class RevokeOnAcquire:
        def __enter__(self):
            revoke()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(rules, "_INFER_LOCK", RevokeOnAcquire())
    fn, args = queued.pop()
    fn(*args)
    assert calls == [] and not enrolled()


def test_revocation_during_detection_stops_next_image(client, monkeypatch):
    from agents.photos import faces
    calls = []

    def detect(data):
        calls.append(len(data))
        if len(calls) == 1:
            revoke()
        return []

    monkeypatch.setattr(faces, "detect", detect)
    assert upload(client).status_code == 202
    assert len(calls) == 1 and not enrolled()
