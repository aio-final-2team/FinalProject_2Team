"""[TEST] 모의 타 교사 지목도 담임 확인용 상담 카드와 거절 안내를 남긴다."""

from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest

from agents.guardrails import refusal
from app.core import config
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_requests import _create


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_mock_other_teacher_keeps_homeroom_card(client, parent, director, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    external = Mock(side_effect=AssertionError("[TEST] mock에서 모델 호출 금지"))
    monkeypatch.setattr(refusal, "OpenAIModel", external)
    response = _create(client, parent, type="consultation", body="[TEST] 옆 반 선생님과 상담하고 싶어요.")
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    consultation = [c for c in store.cards_of(UUID(rid)) if c.kind == "consult_slots"]
    assert len(consultation) == 1
    card, = consultation
    assert (card.assignee_id, card.status) == (seed.TEACHER, "pending")
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    original, reply = detail["messages"]
    assert original["sender_type"] == "user" and reply["sender_type"] == "agent"
    assert reply["body"] == OUT_OF_SCOPE_MESSAGES["other_teacher"]
    assert detail["consultation"]["booking"] is None
    reviews = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    reports = [r for r in reviews if r["target"]["source_id"] == rid]
    assert len(reports) == (1 if design == "a" else 0)
    assert detail["request"]["status"] == ("escalated" if design == "a" else "needs_info")
    if design == "a":
        assert reports[0]["kind"] == "director_report" and reports[0]["reason"].startswith("H7")
        assert not detail["consultation"]["slots"]
    else:
        assert 1 <= len(detail["consultation"]["slots"]) <= 3
    external.assert_not_called()


@pytest.mark.parametrize("kind,body,expected", [
    ("inquiry", "[TEST] 원비 결제해 주세요.", "agent"), ("consultation", "[TEST] 옆 반 선생님과 상담하고 싶어요.", None)])
def test_mock_staff_finds_notice_only_requests(client, parent, teacher, monkeypatch, kind, body, expected):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid = _create(client, parent, type=kind, body=body).json()["request"]["id"]
    row = next(r for r in client.get(f"{BASE}/requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert row["answered_by"] == expected
    listed = client.get(f"{BASE}/requests?answered_by=agent", headers=teacher).json()["items"]
    assert [r["id"] for r in listed] == ([rid] if expected else [])
