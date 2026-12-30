"""[TEST] 등록 안 된 분 하원의 직접 확인 기록(확인·인계 완료·바꾸기·덧붙이기·취소·되돌리기·다른 날)을 검사해요."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest

from sqlalchemy import text

from app import backend
from app.core.care import care_view
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import notes, notifications, request_actions, seed, store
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
        "body": "[TEST] 오늘은 옆집 이모가 데리러 가요",
        "pickup_guardian_id": None,
        "pickup_name": "[TEST] 김이모",
        "pickup_relation": "옆집 이모",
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


def test_unregistered_pickup_records_who_and_what_for_staff_without_leaking_staff_to_parent(
    client, parent, teacher, director, care_backend,
):
    rid = create_pickup(client, parent)

    confirmed = decide(client, teacher, rid, "confirm", pickup_check="guardian_call")
    assert confirmed.status_code == 200, confirmed.text
    care_after_confirm = confirmed.json()["care"]
    assert len(care_after_confirm["pickup_checks"]) == 1
    assert care_after_confirm["pickup_checks"][0]["step"] == "confirm"
    assert care_after_confirm["pickup_checks"][0]["method"] == "guardian_call"
    assert care_after_confirm["pickup_checks"][0]["at"].endswith("+09:00")
    assert "by" not in care_after_confirm["pickup_checks"][0]

    # 원장 화면(교직원 목록)에는 누가 무엇을 확인했는지 보여요.
    item = care_item(client, director, rid)
    assert len(item["pickup_checks"]) == 1
    assert item["pickup_checks"][0]["step"] == "confirm"
    assert item["pickup_checks"][0]["method"] == "guardian_call"
    assert item["pickup_checks"][0]["by"] == "별빛반 선생님"

    # 원장 알림 1건에도 확인 방법이 함께 남아요.
    d_notices = director_notices(care_backend, rid)
    assert len(d_notices) == 1
    assert d_notices[0]["body"] == "미등록 인계자 확인 · 보호자 전화 확인"

    # 학부모 상세에는 교직원 이름·ID를 넣지 않아요(계약표 2.1).
    parent_detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert parent_detail["care"] == care_after_confirm
    assert "별빛반 선생님" not in str(parent_detail)

    # 원장이 직접 신분 확인 후 인계 완료하면 확인자·인계자가 각각 남아요.
    completed = decide(client, director, rid, "complete", pickup_check="id_checked")
    assert completed.status_code == 200, completed.text
    assert [c["step"] for c in completed.json()["care"]["pickup_checks"]] == ["confirm", "complete"]
    assert [c["method"] for c in completed.json()["care"]["pickup_checks"]] == ["guardian_call", "id_checked"]

    # 같은 판 재전송은 중복 기록을 만들지 않아요.
    assert decide(client, director, rid, "complete", pickup_check="id_checked").json() == completed.json()

    final_item = care_item(client, director, rid)
    assert [(c["step"], c["method"], c["by"]) for c in final_item["pickup_checks"]] == [
        ("confirm", "guardian_call", "별빛반 선생님"),
        ("complete", "id_checked", "원장님"),
    ]
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"] == completed.json()["care"]


def test_registered_pickup_and_medication_stay_one_step_and_reject_pickup_check(client, parent, teacher, director):
    reg_id = create_pickup(
        client, parent,
        pickup_guardian_id=str(seed.PARENT),
        pickup_name=None,
        pickup_relation=None,
        body="[TEST] 엄마가 데리러 가요",
    )
    err(
        decide(client, teacher, reg_id, "confirm", pickup_guardian_id=str(seed.PARENT), pickup_check="guardian_call"),
        422, "VALIDATION_FAILED",
    )
    assert decide(client, teacher, reg_id, "confirm", pickup_guardian_id=str(seed.PARENT)).status_code == 200
    err(
        decide(client, teacher, reg_id, "complete", pickup_guardian_id=str(seed.PARENT), pickup_check="id_checked"),
        422, "VALIDATION_FAILED",
    )
    assert decide(client, teacher, reg_id, "complete", pickup_guardian_id=str(seed.PARENT)).status_code == 200
    assert care_item(client, director, reg_id)["pickup_checks"] == []

    med_res = client.post(
        BASE + "/requests",
        headers=parent,
        json={
            "client_request_id": str(uuid4()),
            "type": "medication",
            "child_id": str(seed.CHILD),
            "body": "[TEST] 점심 뒤 시럽 2ml",
            "medication_name": "[TEST] 시럽",
            "medication_dose": "2ml",
            "medication_time": "점심 뒤",
        },
    )
    med_id = med_res.json()["request"]["id"]
    err(decide(client, teacher, med_id, "confirm", pickup_check="guardian_call"), 422, "VALIDATION_FAILED")

    unreg_id = create_pickup(client, parent)
    err(decide(client, teacher, unreg_id, "confirm", pickup_check="invalid_code"), 422, "VALIDATION_FAILED")
    err(
        decide(client, teacher, unreg_id, "reject", reason_text="[TEST] 거절", pickup_check="guardian_call"),
        422, "VALIDATION_FAILED",
    )


def test_legacy_unregistered_decision_without_pickup_check_still_records_actor_honestly(
    client, parent, teacher, director, care_backend,
):
    rid = create_pickup(client, parent)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    assert decide(client, teacher, rid, "complete").status_code == 200
    item = care_item(client, director, rid)
    assert [(c["step"], c["method"], c["by"]) for c in item["pickup_checks"]] == [
        ("confirm", None, "별빛반 선생님"),
        ("complete", None, "별빛반 선생님"),
    ]
    assert [n["body"] for n in director_notices(care_backend, rid)] == ["미등록 인계자 확인"]


def test_parent_edit_clears_old_pickup_checks_until_reconfirmed(client, parent, teacher, director):
    rid = create_pickup(client, parent)
    assert decide(client, teacher, rid, "confirm", pickup_check="guardian_call").status_code == 200
    assert len(care_item(client, director, rid)["pickup_checks"]) == 1

    # 보호자가 오는 분을 바꾸면 옛 확인 기록은 현재 판에서 지워져요.
    patched = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 1, "pickup_name": "[TEST] 박삼촌", "pickup_relation": "삼촌"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["care"]["version"] == 2
    assert patched.json()["care"]["confirmed_at"] is None
    assert patched.json()["care"]["pickup_checks"] == []
    assert care_item(client, director, rid)["pickup_checks"] == []

    # 옛 판 결정은 충돌(409)이에요.
    err(decide(client, teacher, rid, "confirm", version=1, pickup_check="guardian_direct"), 409, "CARD_VERSION_CONFLICT")

    # 새 판을 다시 확인하면 새 확인 기록만 남아요.
    assert decide(client, teacher, rid, "confirm", pickup_check="guardian_direct").status_code == 200
    assert [(c["step"], c["method"], c["by"]) for c in care_item(client, director, rid)["pickup_checks"]] == [
        ("confirm", "guardian_direct", "별빛반 선생님"),
    ]

    # 시간만 바꿔도 다시 확인해야 하므로 현재 판 확인 기록이 비워져요.
    time_edit = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 2, "pickup_time": "17:00"},
    )
    assert time_edit.status_code == 200, time_edit.text
    assert care_item(client, director, rid)["pickup_checks"] == []

    # 등록된 보호자로 바꾸면 미등록 확인 기록이 없고 pickup_check는 받지 않아요.
    to_registered = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 3, "pickup_guardian_id": str(seed.PARENT)},
    )
    assert to_registered.status_code == 200, to_registered.text
    assert to_registered.json()["care"]["unregistered_pickup"] is False
    err(
        decide(client, teacher, rid, "confirm", pickup_guardian_id=str(seed.PARENT), pickup_check="guardian_call"),
        422, "VALIDATION_FAILED",
    )
    assert decide(client, teacher, rid, "confirm", pickup_guardian_id=str(seed.PARENT)).status_code == 200
    assert care_item(client, director, rid)["pickup_checks"] == []


def test_parent_followup_message_clears_pickup_checks(client, parent, teacher, director):
    rid = create_pickup(client, parent)
    assert decide(client, teacher, rid, "confirm", pickup_check="guardian_call").status_code == 200

    msg = client.post(
        f"{BASE}/requests/{rid}/messages",
        headers=parent,
        json={"body": "[TEST] 이모 말고 외할머니가 오실 수도 있어요"},
    )
    assert msg.status_code == 201, msg.text
    assert care_item(client, director, rid)["pickup_checks"] == []

    assert decide(client, teacher, rid, "confirm", pickup_check="id_checked").status_code == 200
    assert [(c["step"], c["method"], c["by"]) for c in care_item(client, director, rid)["pickup_checks"]] == [
        ("confirm", "id_checked", "별빛반 선생님"),
    ]


def test_parent_cancel_and_staff_undo_handle_pickup_checks_safely(client, parent, teacher, director):
    # 취소: 확인 뒤 취소하면 확인 기록은 보존되고 이후 완료는 막혀요.
    cancel_id = create_pickup(client, parent)
    assert decide(client, teacher, cancel_id, "confirm", pickup_check="guardian_call").status_code == 200
    cancelled = client.post(f"{BASE}/requests/{cancel_id}/cancel", headers=parent)
    assert cancelled.status_code == 200, cancelled.text
    assert [(c["step"], c["method"], c["by"]) for c in care_item(client, director, cancel_id)["pickup_checks"]] == [
        ("confirm", "guardian_call", "별빛반 선생님"),
    ]
    err(decide(client, teacher, cancel_id, "complete", pickup_check="id_checked"), 409, "INVALID_TRANSITION")

    # 완료 되돌리기: 인계 기록만 지우고 확인 기록은 남겨요.
    undo_id = create_pickup(client, parent)
    assert decide(client, teacher, undo_id, "confirm", pickup_check="guardian_call").status_code == 200
    assert decide(client, teacher, undo_id, "complete", pickup_check="id_checked").status_code == 200
    err(
        decide(client, teacher, undo_id, "undo", reason_text="[TEST] 실수", pickup_check="id_checked"),
        422, "VALIDATION_FAILED",
    )
    undone = decide(client, teacher, undo_id, "undo", reason_text="[TEST] 다른 아이 것을 잘못 눌렀어요")
    assert undone.status_code == 200, undone.text
    assert [(c["step"], c["method"], c["by"]) for c in care_item(client, director, undo_id)["pickup_checks"]] == [
        ("confirm", "guardian_call", "별빛반 선생님"),
    ]

    # 다시 인계하면 새 인계 확인 기록이 남아요.
    assert decide(client, director, undo_id, "complete", pickup_check="both").status_code == 200
    assert [(c["step"], c["method"], c["by"]) for c in care_item(client, director, undo_id)["pickup_checks"]] == [
        ("confirm", "guardian_call", "별빛반 선생님"),
        ("complete", "both", "원장님"),
    ]


@pytest.mark.parametrize("offset", [-2, 2])
def test_other_day_unregistered_pickup_records_checks_and_keeps_day_notice(
    client, parent, teacher, director, care_backend, offset,
):
    day = datetime.now(KST).date() + timedelta(days=offset)
    rid = create_pickup(client, parent, **({"care_date": str(day)} if offset > 0 else {}))
    if offset < 0:
        if care_backend == "mock":
            store.state().requests[UUID(rid)].care_date = day
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE requests SET care_date=:day WHERE id=:id"), {"day": day, "id": rid})

    assert decide(client, teacher, rid, "confirm", pickup_check="guardian_call").status_code == 200
    assert decide(client, director, rid, "complete", pickup_check="both").status_code == 200

    item = care_item(client, director, rid)
    assert item["care_date"] == str(day)
    assert [(c["step"], c["method"], c["by"]) for c in item["pickup_checks"]] == [
        ("confirm", "guardian_call", "별빛반 선생님"),
        ("complete", "both", "원장님"),
    ]
    parent_notices = [
        n["body"] for n in notices(care_backend, rid)
        if n["kind"] in ("care_confirmed", "completed")
    ]
    assert parent_notices == [
        f"{day.month}월 {day.day}일 요청 · 선생님 확인 완료",
        f"{day.month}월 {day.day}일 요청 · 인계 완료",
    ]


def test_care_view_handles_events_without_actor_name_safely():
    """알림장 러너처럼 actor_name이 없는 이력 목록도 오류 없이 읽어요."""
    now = datetime.now(KST)
    events = [
        {
            "action": "checked",
            "to_status": "assigned",
            "created_at": now,
            "detail": {
                "care_decision": "confirm",
                "pickup_check": "guardian_call",
                "pickup_snapshot": {"pickup_guardian_id": None, "pickup_name": "김이모", "pickup_relation": "이모"},
            },
        },
        {
            "action": "completed",
            "to_status": "completed",
            "created_at": now + timedelta(minutes=10),
            "detail": {"care_decision": "complete", "pickup_check": "id_checked", "result_line": "귀가 요청을 완료 처리했어요"},
        },
    ]
    viewed = care_view(events, "pickup", {"pickup_guardian_id": None, "pickup_name": "김이모", "pickup_relation": "이모"})
    assert [(c["step"], c["method"], c["by"]) for c in viewed["pickup_checks"]] == [
        ("confirm", "guardian_call", None),
        ("complete", "id_checked", None),
    ]
