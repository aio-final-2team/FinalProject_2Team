"""[TEST] 메모리 데모의 등록도 DB와 같은 HTTP 계약을 써요."""

import json

import numpy as np

from agents.photos import faces
from app.core.class_photos import unpack
from app.mock import seed, store
from tests.integration.db.test_mt_face_enrollment import MARKER, SLOTS, URL, detect, diverse_detector, jpeg

UNIT0 = np.eye(512)[0]


def test_registration(client, parent, parent_other, monkeypatch):
    gallery = store.state().face_gallery
    original = set(gallery)
    reference = next(row for row in gallery.values() if row["child_id"] == seed.CHILD)
    monkeypatch.setattr(faces, "detect", diverse_detector(unpack(reference["embedding"])))
    assert client.get(URL, headers=parent_other).status_code == 403
    assert client.get(URL, headers=parent).json()["status"] == "none"
    response = client.post(URL, headers=parent, data={"slots": json.dumps(SLOTS)},
                           files=[("files", (MARKER + ".jpg", jpeg(), "image/jpeg"))] * 30)
    assert response.status_code == 202
    assert client.get(URL, headers=parent).json()["status"] == "ready"
    assert len(store.state().face_gallery) == len(original) + 5
    assert client.delete(URL, headers=parent).status_code == 204
    assert set(store.state().face_gallery) == original
    details = [e.detail for e in store.state().events if e.detail.get("feature") == "face_enrollment"]
    assert MARKER not in json.dumps(details) and "embedding" not in json.dumps(details)


def test_permissions_validation_and_no_temporary_photo_file(client, parent, parent_other, teacher, monkeypatch):
    from tempfile import SpooledTemporaryFile
    from app.core.constants import CONSENT_VERSION

    def fail_rollover(self):
        raise AssertionError("[TEST] 등록 사진은 임시 디스크에도 쓰지 않아요")
    monkeypatch.setattr(SpooledTemporaryFile, "rollover", fail_rollover)
    for actor in (parent_other, teacher):
        assert client.post(URL, headers=actor).status_code == 403
    assert client.get(URL).status_code == 401
    assert client.get(URL.replace(str(seed.CHILD), str(seed.CHILD_OTHER)), headers=parent).status_code == 403
    response = client.post(URL, headers=parent, data={"slots": json.dumps(SLOTS)},
                           files=[("files", (MARKER + ".jpg", b"x" * (2 * 1024 * 1024), "image/jpeg"))])
    assert response.status_code == 422
    assert MARKER not in response.text
    store.state().consents.pop((seed.ORG, seed.PARENT, "child_face", CONSENT_VERSION))
    assert client.get(URL, headers=parent).status_code == 403


def test_withdrawn_child_relinked_in_memory_is_denied(client, parent):
    from app import backend
    backend.class_photos.withdraw(seed.CHILD)
    store.state().children[seed.CHILD].guardian_ids.append(seed.PARENT)
    assert client.get(URL, headers=parent).status_code == 403
    assert client.post(URL, headers=parent).status_code == 403
    assert client.delete(URL, headers=parent).status_code == 403


def test_classroom_list_is_for_its_teacher_only(client, parent, teacher, director, monkeypatch):
    from app import backend
    room = f"/api/v1/classrooms/{seed.CLASS_STAR}/face-enrollments"
    reference = next(row for row in store.state().face_gallery.values() if row["child_id"] == seed.CHILD)
    monkeypatch.setattr(faces, "detect", diverse_detector(unpack(reference["embedding"])))
    assert client.post(URL, headers=parent, data={"slots": json.dumps(SLOTS)},
                       files=[("files", (MARKER + ".jpg", jpeg(), "image/jpeg"))] * 30).status_code == 202
    items = client.get(room, headers=teacher).json()["items"]
    assert len(items) == sum(c.classroom_id == seed.CLASS_STAR for c in store.state().children.values())
    assert all(set(i) == {"child_id", "display_name", "status", "updated_at"} for i in items)
    assert [(i["child_id"], i["updated_at"] is not None) for i in items if i["status"] == "ready"] == [(str(seed.CHILD), True)]
    for actor, target in ((parent, room), (director, room), (teacher, room.replace(str(seed.CLASS_STAR), str(seed.CLASS_SUN)))):
        assert client.get(target, headers=actor).status_code == 403
    backend.class_photos.withdraw(seed.CHILD)
    assert str(seed.CHILD) not in {i["child_id"] for i in client.get(room, headers=teacher).json()["items"]}


def test_failed_registration_tells_the_parent_why_and_never_the_teacher(client, parent, teacher, monkeypatch):
    room = f"/api/v1/classrooms/{seed.CLASS_STAR}/face-enrollments"
    reference = next(row for row in store.state().face_gallery.values() if row["child_id"] == seed.CHILD)
    files = [("files", (MARKER + ".jpg", jpeg(), "image/jpeg"))] * 30

    def upload():
        assert client.post(URL, headers=parent, data={"slots": json.dumps(SLOTS)}, files=files).status_code == 202
        return client.get(URL, headers=parent).json()

    monkeypatch.setattr(faces, "detect", lambda data: [])  # 얼굴이 하나도 안 잡힘
    view = upload()
    assert view["status"] == "failed" and view["reason"] == "few" and view["used"] == 0
    shots = iter([[] if slot["slot"] == "center" else detect(UNIT0) for slot in SLOTS])
    monkeypatch.setattr(faces, "detect", lambda data: next(shots))  # 정면만 안 잡힘 → 장수 문제가 아니라 정면이 빈 것
    view = upload()
    assert (view["reason"], view["missing"]) == ("directions", ["front"])
    monkeypatch.setattr(faces, "detect", lambda data: (_ for _ in ()).throw(RuntimeError("x")))  # 서버 안에서 터짐
    assert upload()["reason"] == "error"
    monkeypatch.setattr(faces, "detect", diverse_detector(unpack(reference["embedding"])))
    ok = upload()
    assert ok["status"] == "ready" and "reason" not in ok  # 성공하면 칸 자체가 없어요
    monkeypatch.setattr(faces, "detect", diverse_detector())  # 이미 등록된 얼굴과 다른 사람
    view = upload()
    assert view["status"] == "failed" and view["reason"] == "mismatch"
    # 담임용 목록은 상태와 시각만 줘요
    items = client.get(room, headers=teacher).json()["items"]
    assert all(set(i) == {"child_id", "display_name", "status", "updated_at"} for i in items)
    assert "reason" not in json.dumps(items) and "mismatch" not in json.dumps(items) and "missing" not in json.dumps(items)
