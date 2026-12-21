"""[TEST] 실제 사진 정리부터 활동 제안 직전까지 확인해요. 외부 모델은 호출하지 않아요."""

from dataclasses import replace
from datetime import date
from uuid import UUID

import pytest

from app import backend
from app.core import class_photos as rules, config, note_activities
from app.mock import seed
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_note_activities import model_answer, suggest
from tests.integration.db.test_class_photos import DAY, assign, auth, created, listing, photo_env as photo_env, publish, revoke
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
    def provider(payload, photos):
        assert payload["photo_ids"] == [str(p["id"]) for p in photos]
        sent.append(payload["photo_ids"])
        return model_answer(payload["photo_ids"])

    monkeypatch.setattr(note_activities, "bounded_openai", provider)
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
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == []
    if mode == "db":
        assert ready_ids() == []
    other = created(photo_env)["id"]
    assert publish(photo_env, [other]).status_code == 200
    assert confirm_empty(client, key).status_code == 204
    if mode == "db":
        assert ready_ids() == [UUID(key)]
    assert suggest(client, auth(), [key, other], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == [[key]]
    assert suggest(client, auth(), [key], note_date=DAY).status_code == 200
    assert confirm_empty(client, key, False).status_code == 204
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == [[key], [key]]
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
    assert suggest(client, auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 1
    assert calls == []


@pytest.mark.parametrize("design", ["legacy", "a"])
@pytest.mark.parametrize("blocked_face", [False, True])
def test_suggest_skips_blocked_photo_and_sends_only_confirmed(photo_env, calls, monkeypatch, blocked_face, design):
    client = photo_env[1]
    blocked = created(photo_env)["id"] if blocked_face else None
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    if blocked is None:
        blocked = created(photo_env)["id"]
    allowed = created(photo_env)["id"]
    assert confirm_empty(client, allowed).status_code == 204
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    response = suggest(client, auth(), [blocked, allowed], note_date=DAY)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["skipped_photo_count"] == 1
    reason = ("교사가 사진 속 모든 얼굴을 확인하고 보호자 동의가 있는 사진을 골라 주세요."
              if blocked_face else "얼굴을 찾지 못했어요. 사진에 아이가 없음을 확인하거나 다른 사진을 골라 주세요.")
    assert data["skipped_photos"] == [{"photo_id": blocked, "reason": reason}]
    assert data["unused_photo_ids"] == [blocked]
    assert data["activities"] and calls == [[allowed]]
    assert all(blocked not in a["photo_ids"] and a["cover_photo_id"] != blocked for a in data["activities"])


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_suggest_all_blocked_returns_reasons_without_ai(photo_env, calls, monkeypatch, design):
    monkeypatch.setattr(rules.faces, "detect", lambda data: [])
    key = created(photo_env)["id"]
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    response = suggest(photo_env[1], auth(), [key], note_date=DAY)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["activities"] == [] and data["unused_photo_ids"] == [key]
    assert data["skipped_photo_count"] == 1
    assert data["skipped_photos"] == [{"photo_id": key, "reason":
        "얼굴을 찾지 못했어요. 사진에 아이가 없음을 확인하거나 다른 사진을 골라 주세요."}]
    assert calls == []


@pytest.mark.parametrize("item", ["ai_processing", "child_info", "child_face"])
def test_suggest_keeps_revoked_consent_photo_out_of_ai(photo_env, calls, monkeypatch, item):
    """예전 A 앞단 필터가 빼던 동의 철회 사진은 최종 동의 검사에서도 AI 요청에 들어가지 않아요."""
    if photo_env[0] != "db":
        pytest.skip("동의 철회는 DB 판에서 확인해요")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    photo = created(photo_env)
    assert assign(photo_env, photo, seed.CHILD).status_code == 200
    key = photo["id"]
    assert suggest(photo_env[1], auth(), [key], note_date=DAY).json()["skipped_photo_count"] == 0
    assert calls == [[key]]
    revoke(item)
    data = suggest(photo_env[1], auth(), [key], note_date=DAY).json()
    assert data["skipped_photo_count"] == 1 and data["activities"] == []
    assert calls == [[key]]
