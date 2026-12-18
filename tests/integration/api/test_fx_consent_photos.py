"""[TEST] 실제 사진 정리부터 활동 제안 직전까지 확인해요. 외부 모델은 호출하지 않아요."""

from datetime import date
from uuid import UUID

import pytest

from app import backend
from app.core import class_photos as rules, note_activities
from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_note_activities import model_answer, suggest
from tests.integration.db.test_class_photos import DAY, auth, created, listing, photo_env as photo_env, publish
from tests.integration.db.test_day_close_tools_db import tool


@pytest.fixture
def calls(photo_env, monkeypatch):
    if photo_env[0] == "db":
        from app.modules.daily_notes import notes
    else:
        from app.mock import notes
    monkeypatch.setattr(backend, "notes", notes)
    monkeypatch.setattr(rules.quality, "blur_score", lambda data: 150)
    monkeypatch.setenv("PHOTO_ACTIVITY_PROVIDER", "openai")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    sent = []
    monkeypatch.setattr(note_activities, "bounded_openai", lambda payload, photos:
                        sent.append(payload["photo_ids"]) or model_answer(payload["photo_ids"]))
    return sent


def confirm_empty(client, key, confirmed=True, actor=seed.TEACHER):
    return client.put(f"{BASE}/class-photos/{key}/no-children", headers=auth(actor), json={"confirmed": confirmed})


def ready_ids():
    return tool(backend.users.get_user(seed.TEACHER), date.fromisoformat(DAY))._ready_photo_ids()


def test_empty_photo_needs_teacher_confirmation_per_photo(photo_env, calls, monkeypatch):
    mode, client = photo_env
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    photo = created(photo_env)
    assert photo["faces"] == [] and photo["blur_score"] == 150 and photo["status"] == "ready"
    key = photo["id"]
    err(suggest(client, auth(), [key], note_date=DAY), 422, "VALIDATION_FAILED")
    assert calls == []
    if mode == "db":
        assert ready_ids() == []
    other = created(photo_env)["id"]
    assert publish(photo_env, [other]).status_code == 200
    assert confirm_empty(client, key).status_code == 204
    if mode == "db":
        assert ready_ids() == [UUID(key)]
    err(suggest(client, auth(), [key, other], note_date=DAY), 422, "VALIDATION_FAILED")
    assert calls == []
    assert suggest(client, auth(), [key], note_date=DAY).status_code == 200
    assert confirm_empty(client, key, False).status_code == 204
    err(suggest(client, auth(), [key], note_date=DAY), 422, "VALIDATION_FAILED")
    assert calls == [[key]]
    assert all(not p["faces"] for p in listing(photo_env)["items"])
    if mode == "db":
        assert ready_ids() == []


def test_empty_confirmation_cannot_override_detected_face_or_scope(photo_env, calls, monkeypatch):
    client = photo_env[1]
    photo = created(photo_env)
    assert photo["faces"]
    err(confirm_empty(client, photo["id"]), 409, "INVALID_TRANSITION")
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]
    for actor in (seed.PARENT, seed.DIRECTOR):
        err(confirm_empty(client, key, actor=actor), 403, "FORBIDDEN_ROLE")
    err(confirm_empty(client, key, actor=seed.TEACHER_OTHER), 404, "NOT_FOUND")
    err(confirm_empty(client, key, "true"), 422, "VALIDATION_FAILED")
    err(suggest(client, auth(), [key], note_date=DAY), 422, "VALIDATION_FAILED")
    assert calls == []
