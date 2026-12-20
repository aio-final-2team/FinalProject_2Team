"""[TEST] 모의 상담에서도 범위 밖 지목은 안내한 뒤 후보 없이 원장 검토로 넘긴다."""

import json
from dataclasses import replace

from app.core import config
from app.mock import seed
from tests.integration.api.helpers import BASE
from tests.integration.api.test_requests import _create


def test_other_teacher_consultation_reports_h7_and_sends_notice(
        client, parent, teacher, teacher_other, director, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    body = "[TEST] 옆 반 선생님과 상담하고 싶어요."
    request = _create(client, parent, type="consultation", body=body).json()["request"]
    assert request["status"] == "received"
    rid = request["id"]
    data = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    original, reply = data["messages"]
    assert (original["sender_type"], original["body"]) == ("user", body)
    assert reply["sender_type"] == "agent" and reply["body"].strip() and "[TEST]" not in reply["body"]
    reports = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    report, = [r for r in reports if r["target"]["source_id"] == rid]
    assert report["kind"] == "director_report" and report["reason"].startswith("H7")
    assert data["request"]["status"] == "escalated"
    stream = client.get(request["stream_url"], headers=parent)
    event, payload = stream.text.strip().split("\n\n")[-1].splitlines()
    assert event == "event: done" and json.loads(payload.removeprefix("data: ")) == {"request_status": "escalated"}
    assert data["consultation"]["slots"] == [] and data["consultation"]["booking"] is None
    cards = client.get(BASE + "/cards?size=100", headers=teacher).json()["items"]
    cards = [c for c in cards if c["request_id"] == rid]
    assert [(c["kind"], c["assignee"]["id"], c["status"]) for c in cards] == [
        ("consult_slots", str(seed.TEACHER), "pending")]
    card, = cards
    assert client.get(f"{BASE}/cards/{card['id']}", headers=teacher).status_code == 200
    assert client.get(f"{BASE}/cards/{card['id']}", headers=teacher_other).status_code == 404
    assert client.get(f"{BASE}/cards/{card['id']}", headers=parent).status_code == 403
    other_cards = client.get(BASE + "/cards?size=100", headers=teacher_other).json()["items"]
    assert not any(c["request_id"] == rid for c in other_cards)
