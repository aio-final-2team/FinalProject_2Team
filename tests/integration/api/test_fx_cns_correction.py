"""[TEST] 지목을 정정한 새 보호자 글은 원장 확인과 별개로 담임 상담을 연다."""

import json
from dataclasses import replace
from datetime import datetime
from uuid import UUID

import pytest

from app.core import config
from app.mock import seed, store
from app.modules.orchestration import entry
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_a_review_api import decide
from tests.integration.api.test_consultations import book, choose
from tests.integration.api.test_requests import _create, notices, request_backend as request_backend
from tests.integration.db.test_consultations import future_day

OTHER = "[TEST] 옆 반 선생님과 상담하고 싶어요."


def start(client, parent, monkeypatch, design="a"):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    result = _create(client, parent, type="consultation", body=OTHER)
    assert result.status_code == 202, result.text
    return result.json()["request"]["id"]


def reports(client, director, rid):
    rows = client.get(BASE + "/staff/reviews", headers=director).json()["items"]
    return [r for r in rows if r["target"]["source_id"] == rid and r["kind"] == "director_report"]


def send(client, parent, rid, body):
    response = client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": body})
    assert response.status_code == 201, response.text
    return response.json()["message"]


def test_correct_after_director_confirmation(request_backend, client, parent, teacher, director, monkeypatch):
    rid = start(client, parent, monkeypatch)
    path = f"{BASE}/requests/{rid}"
    if request_backend == "db":
        assert entry.run_source("request", rid)
    initial = client.get(BASE + "/cards?size=100", headers=teacher).json()["items"]
    confirmation, = [c for c in initial if c["request_id"] == rid and c["kind"] == "consult_slots"]
    old, = reports(client, director, rid)
    assert old["reason"].startswith("H7")
    assert decide(client, director, old["id"]).status_code == 200
    assert reports(client, director, rid)[0]["allowed_actions"] == ["recheck"]
    before = client.get(path, headers=parent).json()
    assert before["request"]["status"] == "escalated" and not before["consultation"]["slots"]
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    message = send(client, parent, rid, f"[TEST] 우리 아이 담임 선생님과 {future_day()} 오후 4시에 상담할게요.")
    if request_backend == "db":
        assert entry.run_source("request", rid)
    data = client.get(path, headers=parent).json()
    assert data["messages"] == [*before["messages"], message]
    assert data["consultation"]["booking"] is None
    err(decide(client, director, old["id"], "recheck", version=2), 409, "CARD_VERSION_CONFLICT")
    slots = data["consultation"]["slots"]
    inbox = client.get(BASE + "/cards?size=100", headers=teacher).json()["items"]
    cards = [c for c in inbox if c["request_id"] == rid]
    assert (data["request"]["status"], len(reports(client, director, rid)), len(cards), bool(slots)) == (
        "needs_info", 0, 1, True)
    card, = cards
    assert card["id"] == confirmation["id"]
    assert card["kind"] == "consult_slots" and card["assignee"]["id"] == str(seed.TEACHER)
    assert len(slots) <= 3 and all(s["status"] == "proposed" for s in slots)
    recipients = [(n["recipient_id"], str(n["card_id"])) for n in notices(request_backend, rid)
                  if n["kind"] == "parent_message"]
    assert recipients == [(seed.TEACHER, card["id"])]
    err(book(client, teacher, card["id"], slots[0], version=confirmation["version"]), 409, "CARD_VERSION_CONFLICT")
    err(book(client, teacher, card["id"], slots[0], version=card["version"]), 409, "SLOT_NOT_CHOSEN")
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    assert client.get(path, headers=parent).json()["consultation"]["booking"] is None
    assert book(client, teacher, card["id"], slots[0], version=card["version"]).status_code == 200


@pytest.mark.parametrize("request_backend", ["mock"], indirect=True)
class TestMockCorrection:
    def test_first_report_notifies_director(self, request_backend, client, parent, director, monkeypatch):
        rid = start(client, parent, monkeypatch)
        report, = reports(client, director, rid)
        assert report["kind"] == "director_report"
        assert [(n["kind"], n["recipient_id"]) for n in notices(request_backend, rid)] == [
            ("director_report", seed.DIRECTOR)]

    def test_new_nomination_then_correction(self, request_backend, client, parent, director, monkeypatch):
        rid = start(client, parent, monkeypatch)
        confirmation, = store.cards_of(UUID(rid))
        old, = reports(client, director, rid)
        send(client, parent, rid, "[TEST] 다른 선생님과 상담 요청합니다.")
        current, = reports(client, director, rid)
        assert current["id"] != old["id"] and current["reason"].startswith("H7")
        assert store.cards_of(UUID(rid)) == [confirmation] and not store.slots_of_request(UUID(rid))
        err(decide(client, director, old["id"]), 409, "CARD_VERSION_CONFLICT")
        assert decide(client, director, current["id"], "recheck").status_code == 200
        store.get_user(seed.TEACHER).is_active = False
        store.state().classroom_staff.append(store.ClassroomStaff(seed.CLASS_STAR, seed.TEACHER_OTHER))
        send(client, parent, rid, "[TEST] 정정합니다. 담임 선생님과 오후 4시에 상담할게요.")
        path = f"{BASE}/requests/{rid}"
        data = client.get(path, headers=parent).json()
        assert not reports(client, director, rid) and data["request"]["status"] == "needs_info"
        assert datetime.fromisoformat(data["consultation"]["slots"][0]["period"]["start"]).hour == 16
        assert {s.teacher_id for s in store.slots_of_request(UUID(rid))} == {seed.TEACHER_OTHER}
        stream = client.get(path + "/stream", headers=parent)
        last = stream.text.strip().split("\n\n")[-1].splitlines()
        assert last[0] == "event: done" and json.loads(last[1].removeprefix("data: ")) == {"request_status": "needs_info"}
        card, = store.cards_of(UUID(rid))
        assert card.id == confirmation.id and card.assignee_id == seed.TEACHER_OTHER
        assert store.get_request(UUID(rid)).body == OTHER

    def test_urgent_correction_keeps_human_review(self, request_backend, client, parent, director, monkeypatch):
        rid = start(client, parent, monkeypatch)
        send(client, parent, rid, "[TEST] 아이가 다쳤어요. 담임 상담을 원해요.")
        current, = reports(client, director, rid)
        assert "긴급" in current["reason"] and not store.slots_of_request(UUID(rid))
        send(client, parent, rid, "[TEST] 내일 상담할 수 있나요?")
        latest, = reports(client, director, rid)
        assert latest["id"] != current["id"] and "긴급" in latest["reason"]
        assert not store.slots_of_request(UUID(rid))
        assert store.get_request(UUID(rid)).status == "escalated"

    def test_absent_teacher_leaves_one_reassignable_card(self, request_backend, client, parent, director, monkeypatch):
        rid = start(client, parent, monkeypatch)
        confirmation, = store.cards_of(UUID(rid))
        store.get_user(seed.TEACHER).is_active = False
        send(client, parent, rid, "[TEST] 담임 상담으로 정정해요.")
        card, = store.cards_of(UUID(rid))
        assert card.id == confirmation.id
        assert (card.kind, card.status, card.assignee_id) == ("consult_slots", "unassigned", None)
        assert not store.slots_of_request(UUID(rid))
        assert [n["recipient_id"] for n in notices(request_backend, rid) if n["kind"] == "new_card"] == [seed.DIRECTOR]
        result = client.post(f"{BASE}/cards/{card.id}/reassign", headers=director,
                             json={"version": card.version, "assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 담임 변경"})
        assert result.status_code == 200, result.text
        assert {s.teacher_id for s in store.slots_of_request(UUID(rid))} == {seed.TEACHER_OTHER}

    def test_legacy_keeps_original_slots(self, request_backend, client, parent, director, monkeypatch):
        rid = start(client, parent, monkeypatch, "legacy")
        path = f"{BASE}/requests/{rid}"
        before = client.get(path, headers=parent).json()
        assert [m["body"] for m in before["messages"]] == [OTHER, "상담은 담임 선생님과 잡을 수 있어요."]
        monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
        message = send(client, parent, rid, "[TEST] 담임 선생님과 상담할게요.")
        after = client.get(path, headers=parent).json()
        assert after["messages"] == [*before["messages"], message]
        assert after["consultation"] == before["consultation"] and len(after["consultation"]["slots"]) == 3
        assert after["request"]["status"] == "needs_info" and not reports(client, director, rid)
        assert len(store.cards_of(UUID(rid))) == 1
