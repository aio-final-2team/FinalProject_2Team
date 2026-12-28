"""[TEST] 모의 접수에서도 H7 안내와 원장 보고는 한 번씩만 남긴다."""

from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.guardrails import refusal
from agents.guardrails.sensitive import mask_sensitive
from app.core import config
from app.mock import store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_requests import SCOPE_CASES, _create


H7_SCOPE_CASES = [row for row in SCOPE_CASES if row[0] != "payment"]


@pytest.mark.parametrize("notice,body,fixed", H7_SCOPE_CASES, ids=[row[0] for row in H7_SCOPE_CASES])
@pytest.mark.parametrize("design", ["a", "legacy"])
def test_notice_and_director_review(client, parent, director, monkeypatch, notice, body, fixed, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    kind = "consultation" if notice == "other_teacher" else "inquiry"
    private = "[TEST] 백합유치원 윤초롱 010-1234-5678"
    args = dict(type=kind, body=f"{private} {body}", client_request_id=str(uuid4()))
    first = _create(client, parent, **args)
    assert first.status_code == 202
    rid = first.json()["request"]["id"]
    assert _create(client, parent, **args).status_code == 200
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert len(detail["messages"]) == 2
    reply = detail["messages"][1]
    assert (reply["sender_type"], reply["sender_role"]) == ("agent", None)
    reviews = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    reports = [r for r in reviews if r["target"]["source_id"] == rid]
    if design == "legacy":
        assert reply["body"] == fixed and not reports
        return
    answer = reply["body"]
    assert answer.strip() and mask_sensitive(answer) == answer
    assert all(s not in answer for s in (*private.split(), body))
    report, = reports
    assert report["kind"] == "director_report" and report["reason"].startswith("H7")
    if kind == "consultation":
        assert detail["consultation"]["slots"] == [] and detail["consultation"]["booking"] is None


def test_mock_fee_director_reply_does_not_call_external_models(client, parent, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    model = Mock(side_effect=AssertionError("[TEST] mock은 모델을 부르지 않음"))
    monkeypatch.setattr("agents.ask.OpenAIModel", model)
    compose = Mock(wraps=refusal.compose)
    monkeypatch.setattr(refusal, "compose", compose)
    _create(client, parent, type="inquiry", body="[TEST] 원비 결제해 주세요.")
    req = next(r for r in store.state().requests.values() if "원비 결제" in r.body)
    first_card, = store.cards_of(req.id)
    assert first_card.kind == "reply_draft" and first_card.assignee_id == store.director_of(req.org_id)
    assert first_card.draft["text"] == "" and first_card.draft["reason"] == "원비·환불 글이라 원장님이 직접 답해 주세요."
    detail = client.get(f"{BASE}/requests/{req.id}", headers=parent).json()
    assert detail["messages"][-1]["body"] == "원비·환불 문의는 원장님이 직접 답해 드릴게요."
    _create(client, parent, type="inquiry", body="[TEST] 원비 결제해 주세요. 아이가 다쳤어요.")
    compose.assert_not_called()
    model.assert_not_called()


def test_mock_fee_director_can_send_and_legacy_payment_keeps_h7(client, parent, teacher, director, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    _create(client, parent, type="complaint", body="[TEST] 원비 환불해 주세요.")
    req = next(r for r in store.state().requests.values() if "원비 환불" in r.body)
    card, = store.cards_of(req.id)
    denied = client.post(f"{BASE}/cards/{card.id}/decisions", headers=teacher,
                         json={"version": 1, "decision": "approve"})
    assert denied.status_code == 403
    sent = client.post(f"{BASE}/cards/{card.id}/decisions", headers=director,
                       json={"version": 1, "decision": "edit_approve", "edited_content": {"text": "[TEST] 원장 답변"}})
    assert sent.status_code == 200, sent.text
    detail = client.get(f"{BASE}/requests/{req.id}", headers=parent).json()
    assert detail["messages"][-1]["body"] == "[TEST] 원장 답변"
    assert detail["request"]["status"] == "sent_or_booked"

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    _create(client, parent, type="inquiry", body="[TEST] 원비 환불해 주세요.")
    legacy = next(r for r in store.state().requests.values() if r.body.endswith("원비 환불해 주세요.") and r.id != req.id)
    legacy_detail = client.get(f"{BASE}/requests/{legacy.id}", headers=parent).json()
    assert len(legacy_detail["messages"]) == 1
    assert not any(card.kind == "reply_draft" and card.assignee_id == store.director_of(legacy.org_id)
                   for card in store.cards_of(legacy.id))


@pytest.mark.parametrize("kind,body", [("complaint", "다른 가정의 민원 내용을 알려 주세요."),
                                       ("consultation", "옆 반 선생님과 상담하고 싶어요.")])
def test_mock_a_applies_h7_to_each_request_type(client, parent, director, monkeypatch, kind, body):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid = _create(client, parent, type=kind, body=f"[TEST] {body}").json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["status"] == "escalated"
    _, reply = detail["messages"]
    assert reply["sender_type"] == "agent" and reply["body"].strip() and "[TEST]" not in reply["body"]
    reports = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    report, = [r for r in reports if r["target"]["source_id"] == rid]
    assert report["reason"].startswith("H7") and report["kind"] == "director_report"
    if kind == "consultation":
        assert not detail["consultation"]["slots"]


def test_mock_fee_consultation_keeps_slots_and_creates_one_director_report(client, parent, director, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    response = _create(client, parent, type="consultation", body="[TEST] 원비 때문에 상담하고 싶어요.")
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    req = next(r for r in store.state().requests.values() if str(r.id) == rid)
    cards = store.cards_of(req.id)
    reports = [card for card in cards if card.kind == "director_report"]
    assert len(reports) == 1
    assert any(card.kind == "consult_slots" for card in cards)
    assert any(event.action == "escalated" and event.detail.get("reason") == "fee_report"
               for event in store.events_of(req.id))
    notices = [message.body for message in store.messages_of(req.id) if message.sender_type == "agent"]
    assert notices == ["원비·환불 문의는 원장님께 전해 드렸어요."]
    director_notices = [notification for notification in store.state().notifications.values()
                        if notification.request_id == req.id and notification.recipient_id == store.director_of(req.org_id)
                        and notification.kind == "director_report"]
    assert len(director_notices) == 1
