"""[TEST] 통학버스 하원 요청의 오경고 제거, 하원 버스 미배정 경고, 바꾸기·덧붙이기·취소·되돌리기·다른 날을 검사해요."""

from datetime import date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core import parent_ask
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import notes, notifications, request_actions, seed, store
from app.modules.requests import care_read
from tests.integration.api.helpers import BASE, err


@pytest.fixture(autouse=True, params=["mock", "db"])
def care_backend(request, monkeypatch):
    if request.param == "db":
        from app.core import users
        from app.modules.daily_notes import notes as db_notes
        from app.modules.notifications import notifications as db_notifications
        from app.modules.requests import requests
        from tests.integration.db.test_daily_notes_runner import booked_lunch
        with request.getfixturevalue("seeded_db").begin() as conn:
            booked_lunch(conn, seed.MENU, store.now().date(), "카레라이스")
        modules = users, requests, db_notes, db_notifications
    else:
        modules = store, request_actions, notes, notifications
    for name, module in zip(("users", "request_actions", "notes", "notifications"), modules, strict=True):
        monkeypatch.setattr(backend, name, module)
    return request.param


def create_pickup(client, parent, **extra):
    payload = {
        "client_request_id": str(uuid4()),
        "type": "pickup",
        "child_id": str(seed.CHILD),
        "body": "[TEST] 통학버스로 하원시켜 주세요",
        "pickup_method": "bus",
        "pickup_time": "16:00",
    }
    res = client.post(BASE + "/requests", headers=parent, json={**payload, **extra})
    assert res.status_code == 202, res.text
    return res.json()["request"]["id"]


def decide(client, actor, rid, decision="confirm", **extra):
    detail = client.get(f"{BASE}/requests/{rid}", headers=actor).json()
    version = (detail.get("care") or {}).get("version", 1)
    return client.post(
        f"{BASE}/requests/{rid}/care-decisions",
        headers=actor,
        json={"decision": decision, "version": version, **extra},
    )


def care_item(client, actor, rid):
    res = client.get(BASE + "/care-requests?size=100", headers=actor)
    assert res.status_code == 200, res.text
    return next(item for item in res.json()["items"] if item["id"] == rid)


def notices(mode, rid):
    if mode == "mock":
        return [n.__dict__ for n in store.state().notifications.values() if str(n.request_id) == str(rid)]
    with transaction() as connection:
        return [dict(n) for n in connection.execute(
            text("SELECT * FROM notifications WHERE request_id=:id ORDER BY id"), {"id": rid}
        ).mappings()]


def director_notices(mode, rid):
    return [n for n in notices(mode, rid) if str(n["recipient_id"]) == str(seed.DIRECTOR)]


def drop_outbound_bus(mode, child_id=seed.CHILD):
    if mode == "mock":
        store.state().bus_stop_children.pop((child_id, "outbound"), None)
    else:
        with transaction() as connection:
            connection.execute(
                text("DELETE FROM bus_stop_children WHERE child_id=:child AND direction='outbound'"),
                {"child": child_id},
            )


def draft_and_line(client, teacher, rid):
    day = store.now().date().isoformat()
    draft = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR),
        "note_date": day,
        "activities": "[TEST] 블록 놀이",
        "supplies": "수건",
    })
    assert draft.status_code in (200, 202), draft.text
    listed = client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": day, "classroom_id": str(seed.CLASS_STAR),
    })
    note = next(n for n in listed.json()["items"] if n["child_id"] == str(seed.CHILD))
    return next(line for line in note["content"]["items"] if line["source"].get("request_id") == rid)


def test_assigned_bus_pickup_has_no_unregistered_warning_and_keeps_route_info(
    client, parent, teacher, director, care_backend,
):
    """[TEST] 하원 버스가 배정된 아이의 버스 하원은 미등록 경고가 뜨지 않고 노선·정류장이 함께 보여요."""
    guard = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()
    assert guard["outbound_bus_assigned"] is True
    assert guard["outbound_bus_stop_name"] == "가상 놀이터(가상)"

    rid = create_pickup(client, parent)
    care = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert care["pickup_method"] == "bus"
    assert care["unregistered_pickup"] is False
    assert care["bus_assigned"] is True
    assert care["bus_route_name"] == "시연 버스(가상)"
    assert care["bus_stop_name"] == "가상 놀이터(가상)"

    for actor in (teacher, director):
        item = care_item(client, actor, rid)
        assert item["pickup_method"] == "bus"
        assert item["unregistered_pickup"] is False
        assert item["bus_assigned"] is True
        assert item["bus_route_name"] == "시연 버스(가상)"
        assert item["bus_stop_name"] == "가상 놀이터(가상)"

    # 버스 하원은 미등록 인계자 확인 방법을 받지 않고 한 번에 확인·인계돼요.
    err(decide(client, teacher, rid, "confirm", pickup_check="guardian_call"), 422, "VALIDATION_FAILED")
    assert decide(client, teacher, rid, "confirm").status_code == 200
    assert director_notices(care_backend, rid) == []
    assert draft_and_line(client, teacher, rid)["value"] == "통학버스 오후 4시 하원 요청이 있었어요"
    assert decide(client, teacher, rid, "complete").status_code == 200
    assert draft_and_line(client, teacher, rid)["value"] == "통학버스 오후 4시 하원 요청이 있었어요 — 귀가 요청을 완료 처리했어요"


def test_inbound_only_child_is_flagged_as_unassigned_outbound_bus(
    client, parent, teacher, director, care_backend,
):
    """[TEST] 등원 버스만 있고 하원 버스가 없는 아이도 미배정으로 구분하며 사람 미등록 알림은 보내지 않아요."""
    drop_outbound_bus(care_backend, seed.CHILD)
    guard = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()
    assert guard["outbound_bus_assigned"] is False
    assert guard["outbound_bus_stop_name"] is None

    rid = create_pickup(client, parent)
    care = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert care["pickup_method"] == "bus"
    assert care["unregistered_pickup"] is False
    assert care["bus_assigned"] is False
    assert care["bus_route_name"] is None
    assert care["bus_stop_name"] is None

    item = care_item(client, director, rid)
    assert item["bus_assigned"] is False
    assert item["unregistered_pickup"] is False
    assert decide(client, teacher, rid, "confirm").status_code == 422
    assert decide(client, teacher, rid, "confirm", bus_check=True).status_code == 200
    assert director_notices(care_backend, rid) == []


def test_plain_text_mentioning_bus_is_not_classified_by_keyword_matching(client, parent, teacher):
    """[TEST] 본문에 '버스'라는 낱말이 있어도 pickup_method가 없으면 코드가 뜻을 짐작하지 않아요."""
    rid = create_pickup(
        client, parent,
        pickup_method=None,
        pickup_guardian_id=None,
        body="[TEST] 오늘 16시 버스로 하원해요",
    )
    care = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    assert care["pickup_method"] is None
    assert care["unregistered_pickup"] is True
    assert care["bus_assigned"] is None


def test_ai_structured_extraction_for_bus_pickup():
    """[TEST] AI가 구조화 값으로 pickup_method='bus'를 돌려줄 때만 버스로 채우고 '버스'를 사람 이름으로 넣지 않아요."""
    today = date(2026, 12, 24)
    bus_plan = parent_ask.validate(
        {"send": {"type": "pickup", "date": "2026-12-25", "care": {"pickup_method": "bus", "pickup_name": "버스"}}},
        today,
        text="[TEST] 내일 버스로 하원해요",
    )
    assert bus_plan["send"]["care"] == {"pickup_method": "bus"}

    normal_plan = parent_ask.validate(
        {"send": {"type": "pickup", "date": "2026-12-25", "care": {"pickup_name": "박민수"}}},
        today,
        text="[TEST] 내일 박민수 삼촌이 데리러 가요",
    )
    assert "pickup_method" not in normal_plan["send"]["care"]

    class FakeModel:
        def json(self, system, user):
            return {"pickup_method": "bus", "pickup_name": None, "pickup_relation": None}

    proposed = care_read.propose("pickup", "[TEST] 오늘 버스로 하원시켜 주세요", ["pickup_name", "pickup_relation"], FakeModel())
    assert proposed == {"pickup_method": "bus"}
    assert care_read.empty_fields("pickup", {"pickup_method": "bus", "care_date_source": None}) == ["care_date"]


def test_bus_pickup_validation_rejects_medication_and_mixed_person_fields(client, parent):
    med = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": str(uuid4()),
        "type": "medication",
        "child_id": str(seed.CHILD),
        "body": "[TEST] 시럽",
        "pickup_method": "bus",
    })
    assert med.status_code == 422, med.text

    for bad in (
        {"pickup_guardian_id": str(seed.PARENT)},
        {"pickup_name": "[TEST] 김이모"},
        {"pickup_relation": "이모"},
    ):
        res = client.post(BASE + "/requests", headers=parent, json={
            "client_request_id": str(uuid4()),
            "type": "pickup",
            "child_id": str(seed.CHILD),
            "body": "[TEST] 버스",
            "pickup_method": "bus",
            **bad,
        })
        assert res.status_code == 422, res.text


def test_edit_followup_cancel_undo_and_other_day_with_bus_pickup(
    client, parent, teacher, director, care_backend,
):
    # 미등록 사람 -> 통학버스로 변경: 미등록 해제, 원장 미등록 알림 없음
    person_id = create_pickup(
        client, parent,
        pickup_method=None,
        pickup_guardian_id=None,
        pickup_name="[TEST] 김이모",
        pickup_relation="이모",
        body="[TEST] 처음엔 이모가 온다고 했어요",
    )
    to_bus = client.patch(
        f"{BASE}/requests/{person_id}/care",
        headers=parent,
        json={"version": 1, "pickup_method": "bus"},
    )
    assert to_bus.status_code == 200, to_bus.text
    care = to_bus.json()["care"]
    assert care["pickup_method"] == "bus"
    assert care["pickup_name"] is None
    assert care["pickup_relation"] is None
    assert care["unregistered_pickup"] is False
    assert care["bus_assigned"] is True
    assert director_notices(care_backend, person_id) == []
    assert client.get(f"{BASE}/requests/{person_id}", headers=parent).json()["request"]["title"] == "통학버스 · 16:00"

    # 통학버스 -> 미등록 사람으로 변경: 다시 미등록 경고 발생
    to_person = client.patch(
        f"{BASE}/requests/{person_id}/care",
        headers=parent,
        json={"version": 2, "pickup_method": "person", "pickup_name": "[TEST] 박삼촌", "pickup_relation": "삼촌"},
    )
    assert to_person.status_code == 200, to_person.text
    assert to_person.json()["care"]["pickup_method"] == "person"
    assert to_person.json()["care"]["unregistered_pickup"] is True
    assert to_person.json()["care"]["bus_assigned"] is None

    # 통학버스 -> 등록 보호자로 변경(pickup_method 생략): 버스 해제
    bus_id = create_pickup(client, parent)
    to_guardian = client.patch(
        f"{BASE}/requests/{bus_id}/care",
        headers=parent,
        json={"version": 1, "pickup_guardian_id": str(seed.PARENT)},
    )
    assert to_guardian.status_code == 200, to_guardian.text
    assert to_guardian.json()["care"]["pickup_method"] == "person"
    assert to_guardian.json()["care"]["bus_assigned"] is None
    assert to_guardian.json()["care"]["unregistered_pickup"] is False

    # 추가 글·완료 되돌리기·취소·다른 날
    other_id = create_pickup(client, parent, care_date=str(datetime.now(KST).date() + timedelta(days=2)))
    assert client.post(
        f"{BASE}/requests/{other_id}/messages", headers=parent, json={"body": "[TEST] 정류장에서 할머니가 받아요"}
    ).status_code == 201
    assert decide(client, teacher, other_id, "confirm").status_code == 200
    assert decide(client, director, other_id, "complete").status_code == 200
    assert decide(client, teacher, other_id, "undo", reason_text="[TEST] 아직 출발 전이에요").status_code == 200
    assert client.post(f"{BASE}/requests/{other_id}/cancel", headers=parent).status_code == 200
    cancelled_item = care_item(client, director, other_id)
    assert cancelled_item["pickup_method"] == "bus"
    assert cancelled_item["bus_assigned"] is True
    assert director_notices(care_backend, other_id) == []
