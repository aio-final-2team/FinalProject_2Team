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


@pytest.mark.parametrize("notice,body,fixed", SCOPE_CASES, ids=[row[0] for row in SCOPE_CASES])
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


def test_mock_reports_before_reply_and_does_not_call_external_models(client, parent, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    model = Mock(side_effect=AssertionError("[TEST] mock은 모델을 부르지 않음"))
    monkeypatch.setattr("agents.ask.OpenAIModel", model)
    compose = Mock(wraps=refusal.compose)
    monkeypatch.setattr(refusal, "compose", compose)
    _create(client, parent, type="inquiry", body="[TEST] 원비 결제해 주세요.")
    review, = store.state().agent_reviews.values()
    req = next(r for r in store.state().requests.values() if str(r.id) == review["source_id"])
    assert review["input_version"] == store.messages_of(req.id)[0].id
    _create(client, parent, type="inquiry", body="[TEST] 원비 결제해 주세요. 아이가 다쳤어요.")
    compose.assert_called_once_with("payment", enabled=False)
    model.assert_not_called()


@pytest.mark.parametrize("kind", ["complaint", "consultation"])
def test_mock_a_applies_h7_to_each_request_type(client, parent, director, monkeypatch, kind):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid = _create(client, parent, type=kind, body="[TEST] 원비 결제해 주세요.").json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["status"] == "escalated"
    _, reply = detail["messages"]
    assert reply["sender_type"] == "agent" and reply["body"].strip() and "[TEST]" not in reply["body"]
    reports = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    report, = [r for r in reports if r["target"]["source_id"] == rid]
    assert report["reason"].startswith("H7") and report["kind"] == "director_report"
    if kind == "consultation":
        assert not detail["consultation"]["slots"]
