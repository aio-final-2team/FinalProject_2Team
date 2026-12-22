"""[TEST] 모의 저장소도 상담 보호자의 필수 항목 누락을 저장 전에 막아요."""

from unittest.mock import Mock

import pytest

from app import backend
from app.core import jobs, media
from app.core.consents import required_items
from app.core.constants import CONSENT_VERSION
from app.mock import consultation_notes, seed, store
from tests.integration.api.test_consultations import audio_context as audio_context, audio_upload


@pytest.fixture
def consultation_backend(monkeypatch):
    monkeypatch.setattr(backend, "users", store)
    monkeypatch.setattr(backend, "consultation_notes", consultation_notes)
    return "mock"


@pytest.mark.parametrize("version", [CONSENT_VERSION, "previous"])
def test_mock_parent_requirements_block_before_audio_save(audio_context, client, teacher, monkeypatch, version):
    ctx = audio_context
    child = store.state().children[seed.CHILD]
    child.guardian_ids.append(seed.PARENT_OTHER)
    assert backend.consents.get(store.get_user(seed.PARENT_OTHER))["complete"]
    save = Mock(wraps=media.save)
    dispatch = Mock(wraps=jobs.dispatch)
    monkeypatch.setattr(media, "save", save)
    monkeypatch.setattr(jobs, "dispatch", dispatch)
    for item in required_items("parent"):
        current = (seed.ORG, seed.PARENT, item, CONSENT_VERSION)
        agreed_at = store.state().consents.pop(current)
        if version != CONSENT_VERSION:
            store.state().consents[seed.ORG, seed.PARENT, item, version] = agreed_at
        assert not backend.consents.get(store.get_user(seed.PARENT))["complete"]
        response = audio_upload(client, teacher, ctx)
        actual = (response.status_code, save.call_count, dispatch.call_count, len(store.state().consultation_notes))
        print("[TEST] recording mock", version, item, "http/save/dispatch/notes", actual)
        assert actual == (422, 0, 0, 0)
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"
        assert response.json()["error"]["details"]["field"] == "booking_id"
        assert not any(p.is_file() for p in ctx.root.rglob("*"))
        store.state().consents[current] = agreed_at
        if version != CONSENT_VERSION:
            store.state().consents.pop((seed.ORG, seed.PARENT, item, version))
