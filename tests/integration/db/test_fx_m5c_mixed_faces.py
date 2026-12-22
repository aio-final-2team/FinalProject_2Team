"""[TEST] 전원 동의·기준 얼굴이 있어도 미확인 얼굴을 섞은 사진은 AI로 보내지 않아요."""

from uuid import UUID
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from sqlalchemy import text

from agents.photos.faces import Face
from app import backend
from app.core import class_photos as rules, note_activities
from app.core.db import transaction
from app.mock import seed
from app.modules.daily_notes import notes
from app.modules.photos import class_photos as photos
from tests.integration.api.test_fx_consent_roster import complete_roster
from tests.integration.api.test_note_activities import model_answer, suggest
from tests.integration.db.test_class_photos import (
    DAY, OTHER, VECTORS, assign, auth, created, listing, photo_env as photo_env,
)

pytestmark = pytest.mark.parametrize("photo_env", ["db"], indirect=True)


@pytest.fixture(params=[True, False], ids=["virtual", "real"])
def full_class(photo_env, request, monkeypatch):
    complete_roster("db")
    with transaction() as connection:
        connection.execute(text("UPDATE organizations SET is_virtual=:virtual WHERE id=:id"),
                           {"virtual": request.param, "id": seed.ORG})
        children, face_consented = photos.context(connection, seed.ORG)
        roster = {key for key, child in children.items() if child["classroom_id"] == seed.CLASS_STAR}
        ai_consented = photos.ai_consented_children(connection, seed.ORG)
        gallery = set(connection.scalars(text("SELECT child_id FROM face_gallery WHERE org_id=:org"),
                                         {"org": seed.ORG}))
    assert len(roster) > 1 and roster <= face_consented & ai_consented & gallery
    monkeypatch.setattr(backend, "notes", notes)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    monkeypatch.setenv("TYPESAFE_API_KEY", "[TEST]")
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    jev = AsyncMock(return_value=httpx.Response(
        200, request=httpx.Request("POST", "https://test.invalid"),
        json={"answers": {"answer": {"type": "noul", "noul": 0.6}}}))
    openai = Mock(side_effect=lambda payload, photos: model_answer(payload["photo_ids"]))
    monkeypatch.setattr(httpx.AsyncClient, "post", jev)
    monkeypatch.setattr(note_activities, "bounded_openai", openai)
    return jev, openai


def detected_faces(monkeypatch, mixed):
    faces = [Face([20, 20, 130, 150], .99, VECTORS[0])]
    if mixed:
        faces.append(Face([160, 20, 270, 150], .99, VECTORS[9]))
    detect = Mock(return_value=faces)
    monkeypatch.setattr(rules.faces, "detect", detect)
    return detect


def saved_faces(photo_id):
    with transaction() as connection:
        return photos.faces_of(connection, seed.ORG, [UUID(photo_id)])


@pytest.mark.parametrize("mixed", [True, False], ids=["mixed", "identified_only"])
def test_jev_checks_every_detected_face_with_full_class(photo_env, full_class, monkeypatch, mixed):
    jev, openai = full_class
    detect = detected_faces(monkeypatch, mixed)
    photo = created(photo_env)
    faces = saved_faces(photo["id"])
    assert detect.call_count == 1
    assert {face["child_id"] for face in faces} == ({seed.CHILD, None} if mixed else {seed.CHILD})
    assert all(face["decided_by"] is None for face in faces)
    assert all(face["embedding"] is None for face in faces if face["child_id"] is None)
    assert jev.await_count == int(not mixed) and openai.call_count == 0
    assert photo["blur_score"] == 150 and photo["status"] == ("ready" if mixed else "blurry")
    print(f"[TEST] mixed={mixed} faces={len(faces)} detect={detect.call_count} "
          f"Jev={jev.await_count} status={photo['status']} blur={photo['blur_score']}")


def test_activity_waits_until_teacher_identifies_unknown_face(photo_env, full_class, monkeypatch):
    jev, openai = full_class
    detected_faces(monkeypatch, True)
    photo = created(photo_env)
    key = photo["id"]
    faces = saved_faces(key)
    assert photo["status"] == "ready" and photo["blur_score"] == 150
    assert {face["child_id"] for face in faces} == {seed.CHILD, None}
    unknown_id = next(face["id"] for face in faces if face["child_id"] is None)
    assert all(face["decided_by"] is None for face in faces)

    def blocked():
        response = suggest(photo_env[1], auth(), [key], note_date=DAY)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["activities"] == [] and result["skipped_photo_count"] == 1
        assert [photo["photo_id"] for photo in result["skipped_photos"]] == [key]
        assert openai.call_count == jev.await_count == 0

    blocked()
    # 지정된 아이만 교사가 확인해도 미확인 얼굴은 남아 있어요.
    known = next(face for face in photo["faces"] if face["child_id"] is not None)
    assert assign(photo_env, {**photo, "faces": [known]}, seed.CHILD).status_code == 200
    blocked()
    unknown = next(face for face in photo["faces"] if face["child_id"] is None)
    assert assign(photo_env, {**photo, "faces": [unknown]}, None).status_code == 200
    assert next(face for face in saved_faces(key) if face["id"] == unknown_id)["decided_by"] == seed.TEACHER
    blocked()  # 확인자만 있고 아이가 정해지지 않았다면 전송 동의를 증명하지 못해요.

    assert assign(photo_env, {**photo, "faces": [unknown]}, OTHER).status_code == 200
    faces = saved_faces(key)
    assert {face["child_id"] for face in faces} == {seed.CHILD, OTHER}
    assert all(face["decided_by"] == seed.TEACHER for face in faces)
    response = suggest(photo_env[1], auth(), [key], note_date=DAY)
    assert response.status_code == 200, response.text
    assert response.json()["skipped_photo_count"] == 0
    assert openai.call_count == 1 and jev.await_count == 0
    assert openai.call_args.args[0]["photo_ids"] == [key]
    assert listing(photo_env)["items"][0]["blur_score"] == 150
    print("[TEST] activity=skipped/skipped/skipped->sent OpenAI=0/0/0->1 Jev=0 teacher=both_identified blur=150")
