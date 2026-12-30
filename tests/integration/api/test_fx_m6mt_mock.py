"""[TEST] 같은 글을 다시 접수해도 보호자 영수증과 교사 검토는 늘지 않는다."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from app.core import config
from app.mock import seed, store
from tests.integration.api.helpers import BASE


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_mixed_request(client, parent, teacher, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    parts = [dict(work_type="complaint", quote="[TEST] 안내가 부족해요."),
             dict(work_type="consultation", quote="내일 면담을 신청합니다.")]
    monkeypatch.setattr(store, "_mock_proposal", lambda _: {"items": parts})
    payload = dict(client_request_id=str(uuid4()), type="complaint", child_id=str(seed.CHILD),
                   body=" ".join(p["quote"] for p in parts))
    url = BASE + "/requests"
    new = client.post(url, json=payload, headers=parent)
    assert new.status_code == 202
    rid = new.json()["request"]["id"]
    stream = f"{url}/{rid}/stream"
    assert new.json() == {"request": dict(id=rid, status="received", stream_url=stream)}
    again = client.post(url, json=payload, headers=parent)
    assert again.status_code == 200
    assert again.json() == {"request": dict(id=rid, status="awaiting_review", stream_url=stream)}
    detail = client.get(f"{url}/{rid}", headers=parent).json()
    assert detail["request"]["type"] == "complaint" and len(detail["messages"]) == 1
    assert detail["consultation"] is None
    assert [c.kind for c in store.cards_of(UUID(rid))] == ["reply_draft"]
    reviews = BASE + "/staff/reviews"
    assert client.get(reviews, headers=parent).status_code == 403
    rows = client.get(reviews, headers=teacher).json()["items"]
    assert [r["target"]["work_type"] for r in rows if r["target"]["source_id"] == rid] == (
        ["consultation"] if design == "a" else [])


def test_confirmed_followup_only_contains_its_quote(client, parent, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    question, times = "[TEST] 신청서 마감은 언제예요?", "내일 면담도 신청합니다."
    parts = [dict(work_type="inquiry", quote=question), dict(work_type="consultation", quote=times)]
    monkeypatch.setattr(store, "_mock_proposal", lambda _: {"items": parts})
    incoming = client.post(BASE + "/requests", headers=parent, json=dict(
        client_request_id=str(uuid4()), type="inquiry", body=question + " " + times, child_id=str(seed.CHILD)))
    rid = incoming.json()["request"]["id"]
    url = BASE + "/staff/reviews"
    review, = [r for r in client.get(url, headers=teacher).json()["items"] if r["target"]["source_id"] == rid]
    assert "create_followup" in review["allowed_actions"]
    response = client.post(f"{url}/{review['id']}/decisions", headers=teacher,
                           json=dict(version=review["version"], action="create_followup"))
    assert response.status_code == 200, response.text
    followup = store.get_request(UUID(response.json()["followup_request_id"]))
    assert (followup.type, followup.body) == ("consultation", times)


def test_urgent_text_reports_once_and_keeps_other_job(client, parent, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    parts = [dict(work_type="complaint", quote="[TEST] 친구가 밀어서 무릎을 다쳤어요."),
             dict(work_type="consultation", quote="내일 면담도 신청합니다.", risk_level="urgent",
                  risk_category="child_safety")]
    monkeypatch.setattr(store, "_mock_proposal", lambda _: {"items": parts})
    rid = client.post(BASE + "/requests", headers=parent, json=dict(
        client_request_id=str(uuid4()), type="complaint", child_id=str(seed.CHILD),
        body=" ".join(p["quote"] for p in parts))).json()["request"]["id"]
    assert store.get_request(UUID(rid)).status == "escalated"
    rows = [r for r in store.state().agent_reviews.values() if str(r["source_id"]) == rid]
    assert sorted((r["kind"], r["work_type"]) for r in rows) == [
        ("consult_slots", "consultation"), ("director_report", "complaint")]


@pytest.mark.parametrize("intent,items,expected", [
    ("notice", None, ["inquiry"]), ("ask", [dict(work_type="pickup", quote="[TEST] 할머니가 4시에 가요.")], ["pickup"])])
def test_every_inquiry_is_visible_to_teacher(client, parent, teacher, monkeypatch, intent, items, expected):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(store, "_mock_proposal", lambda _: dict(intent=intent, risk_level="normal", items=items))
    rid = client.post(BASE + "/requests", headers=parent, json=dict(
        client_request_id=str(uuid4()), type="inquiry", child_id=str(seed.CHILD),
        body="[TEST] 할머니가 4시에 가요.")).json()["request"]["id"]
    rows = client.get(BASE + "/staff/reviews", headers=teacher).json()["items"]
    assert [r["target"]["work_type"] for r in rows if r["target"]["source_id"] == rid] == expected
    assert len(store.cards_of(UUID(rid))) == (0 if intent == "notice" else 1)
    if intent == "notice":  # 답을 바라지 않는 글은 담임이 확인하면 보호자에게도 끝난 요청으로 보여요
        row = next(r for r in rows if r["target"]["source_id"] == rid)
        done = client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=teacher,
                           json=dict(version=row["version"], action="confirm"))
        assert done.status_code == 200, done.text
        shown = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]
        assert (shown["status"], shown["status_label"]) == ("completed", "선생님이 확인했어요")
