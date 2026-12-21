"""[TEST] 메모리 데모의 등록도 DB와 같은 HTTP 계약을 써요."""

import json

from agents.photos import faces
from app.core.class_photos import open_embedding, unpack
from app.mock import seed, store
from tests.integration.db.test_mt_face_enrollment import MARKER, SLOTS, URL, diverse_detector, jpeg


def test_registration(client, parent, parent_other, monkeypatch):
    gallery = store.state().face_gallery
    original = set(gallery)
    reference = next(row for row in gallery.values() if row["child_id"] == seed.CHILD)
    monkeypatch.setattr(faces, "detect", diverse_detector(unpack(open_embedding(reference["embedding"], table="face_gallery"))))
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
