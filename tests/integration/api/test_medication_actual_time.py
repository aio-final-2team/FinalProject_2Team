"""[TEST] 투약 완료 시 실제 먹인 시각(actual_time)을 선택으로 남기고 알림·알림장·되돌리기에서 같은 시각을 보이는지 검사해요."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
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


@pytest.fixture(autouse=True)
def medication_clock(monkeypatch):
    from app.core import care
    monkeypatch.setattr(care, "care_now", lambda: datetime.now(KST).replace(hour=18, minute=0, second=0, microsecond=0))


def create_med(client, parent, **extra):
    payload = {
        "client_request_id": str(uuid4()),
        "type": "medication",
        "child_id": str(seed.CHILD),
        "body": "[TEST] 점심 뒤 시럽 2mL 먹여 주세요",
        "medication_name": "[TEST] 시럽",
        "medication_dose": "2mL",
        "medication_time": "점심 뒤",
    }
    res = client.post(BASE + "/requests", headers=parent, json={**payload, **extra})
    assert res.status_code == 202, res.text
    return res.json()["request"]["id"]


def decide(client, actor, rid, decision="confirm", **extra):
    detail = client.get(f"{BASE}/requests/{rid}", headers=actor).json()
    version = (detail.get("care") or {}).get("version", 1)
    if extra.get("actual_time"):
        extra.setdefault("actual_date", detail["care"]["care_date"])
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


def events(mode, rid):
    if mode == "mock":
        return [e.__dict__ for e in store.events_of(UUID(rid))]
    with transaction() as connection:
        return [dict(e) for e in connection.execute(
            text("SELECT * FROM events WHERE request_id=:id ORDER BY id"), {"id": rid}
        ).mappings()]


def draft_and_line(client, teacher, rid, day=None):
    target_day = day or store.now().date().isoformat()
    draft = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR),
        "note_date": target_day,
        "activities": "[TEST] 블록 놀이",
        "supplies": "수건",
    })
    assert draft.status_code in (200, 202), draft.text
    listed = client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": target_day, "classroom_id": str(seed.CLASS_STAR),
    })
    assert listed.status_code == 200, listed.text
    note = next(n for n in listed.json()["items"] if n["child_id"] == str(seed.CHILD))
    return next(line for line in note["content"]["items"] if line["source"].get("request_id") == rid)


def test_default_medication_complete_keeps_one_tap_path_without_fabricating_time(
    client, parent, teacher, care_backend,
):
    """[TEST] 실제 먹인 시각을 비우면 단추 누른 시각을 쓰지 않고 기존 기본 문장을 유지해요."""
    rid = create_med(client, parent)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    done = decide(client, teacher, rid, "complete")
    assert done.status_code == 200, done.text
    care = done.json()["care"]
    assert care["actual_time"] is None
    assert care["result_line"] == "투약 완료 처리했어요"
    assert care_item(client, teacher, rid)["actual_time"] is None
    completed_notices = [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"]
    assert completed_notices == ["투약 완료"]
    line = draft_and_line(client, teacher, rid)
    assert line["value"] == "[TEST] 시럽 2mL, 점심 뒤 — 투약 완료 처리했어요"


def test_explicit_actual_time_syncs_detail_list_notification_and_note(
    client, parent, teacher, director, care_backend,
):
    """[TEST] 선생님이 고른 실제 투약 시각이 상세·목록·보호자 알림·알림장에 똑같이 들어가요."""
    rid = create_med(client, parent)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    done = decide(client, teacher, rid, "complete", actual_time="12:40")
    assert done.status_code == 200, done.text
    care = done.json()["care"]
    assert care["actual_time"] == "12:40"
    assert care["result_line"] == "12:40에 투약했어요"

    parent_care = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
    assert parent_care["actual_time"] == "12:40"
    assert parent_care["result_line"] == "12:40에 투약했어요"

    for actor in (teacher, director):
        item = care_item(client, actor, rid)
        assert item["actual_time"] == "12:40"
        assert item["result_line"] == "12:40에 투약했어요"

    completed_notices = [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"]
    assert completed_notices == ["12:40 투약 완료"]

    line = draft_and_line(client, teacher, rid)
    assert line["value"] == "[TEST] 시럽 2mL, 점심 뒤 — 12:40에 투약했어요"

    if care_backend == "db":
        comp_event = next(e for e in events(care_backend, rid) if e["detail"].get("care_decision") == "complete")
        assert comp_event["detail"].get("unexpected_time_count") == 0


@pytest.mark.parametrize("memo,expected", [
    ("[TEST] 점심 뒤 잘 먹었어요", "12:40 투약 · [TEST] 점심 뒤 잘 먹었어요"),
    ("[TEST] 12:40에 잘 먹었어요", "[TEST] 12:40에 잘 먹었어요"),
])
def test_actual_time_with_result_line_avoids_duplicate_time(
    client, parent, teacher, care_backend, memo, expected,
):
    rid = create_med(client, parent)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    done = decide(client, teacher, rid, "complete", actual_time="12:40", result_line=memo)
    assert done.status_code == 200, done.text
    assert done.json()["care"]["actual_time"] == "12:40"
    assert done.json()["care"]["result_line"] == expected
    assert draft_and_line(client, teacher, rid)["value"] == f"[TEST] 시럽 2mL, 점심 뒤 — {expected}"
    assert [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"] == ["12:40 투약 완료"]


def test_actual_time_validation_rejects_bad_format_wrong_step_and_pickup(client, parent, teacher):
    med_id = create_med(client, parent)
    err(decide(client, teacher, med_id, "confirm", actual_time="12:40"), 422, "VALIDATION_FAILED")
    err(decide(client, teacher, med_id, "reject", reason_text="[TEST] 사유", actual_time="12:40"), 422, "VALIDATION_FAILED")
    assert decide(client, teacher, med_id, "confirm").status_code == 200
    for bad in ("25:99", "점심", "", "9:5"):
        err(decide(client, teacher, med_id, "complete", actual_time=bad), 422, "VALIDATION_FAILED")
    assert decide(client, teacher, med_id, "complete", actual_time="12:40").status_code == 200
    err(decide(client, teacher, med_id, "undo", reason_text="[TEST] 실수", actual_time="12:40"), 422, "VALIDATION_FAILED")

    pickup_res = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": str(uuid4()),
        "type": "pickup",
        "child_id": str(seed.CHILD),
        "body": "[TEST] 엄마가 데리러 가요",
        "pickup_guardian_id": str(seed.PARENT),
    })
    pickup_id = pickup_res.json()["request"]["id"]
    assert decide(client, teacher, pickup_id, "confirm", pickup_guardian_id=str(seed.PARENT)).status_code == 200
    err(
        decide(client, teacher, pickup_id, "complete", pickup_guardian_id=str(seed.PARENT), actual_time="16:10"),
        422, "VALIDATION_FAILED",
    )


def test_undo_recomplete_edit_followup_and_cancel_keep_actual_time_consistent(
    client, parent, teacher, care_backend,
):
    rid = create_med(client, parent)
    draft_and_line(client, teacher, rid)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    assert decide(client, teacher, rid, "complete", actual_time="12:40").status_code == 200
    assert draft_and_line(client, teacher, rid)["value"] == "[TEST] 시럽 2mL, 점심 뒤 — 12:40에 투약했어요"

    # 되돌리기: 현재 실제 시각은 비우고, 되돌림 기록·알림에 12:40을 남겨 어떤 완료가 취소됐는지 알려요.
    undone = decide(client, teacher, rid, "undo", reason_text="[TEST] 시각을 잘못 적었어요")
    assert undone.status_code == 200, undone.text
    care = undone.json()["care"]
    assert care["actual_time"] is None
    assert care["result_line"] is None
    assert care["completed_at"] is None
    assert care["undone"]["actual_time"] == "12:40"
    assert care_item(client, teacher, rid)["actual_time"] is None
    undone_notices = [n["body"] for n in notices(care_backend, rid) if n["kind"] == "care_undone"]
    assert undone_notices == [
        "선생님이 12:40 투약 완료를 되돌렸어요. 아직 투약 전이에요. 이유: [TEST] 시각을 잘못 적었어요",
    ]
    assert draft_and_line(client, teacher, rid)["value"] == (
        "[TEST] 시럽 2mL, 점심 뒤 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)"
    )

    # 12:55로 다시 완료: 상세·목록·알림·알림장 모두 12:55, undone은 사라져요.
    redone = decide(client, teacher, rid, "complete", actual_time="12:55")
    assert redone.status_code == 200, redone.text
    assert redone.json()["care"]["actual_time"] == "12:55"
    assert redone.json()["care"]["result_line"] == "12:55에 투약했어요"
    assert redone.json()["care"]["undone"] is None
    assert care_item(client, teacher, rid)["actual_time"] == "12:55"
    assert [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"] == [
        "12:40 투약 완료", "12:55 투약 완료",
    ]
    assert draft_and_line(client, teacher, rid)["value"] == "[TEST] 시럽 2mL, 점심 뒤 — 12:55에 투약했어요"

    # 다시 되돌린 뒤 시각 없이 완료하면 기본 문장으로 돌아가요.
    assert decide(client, teacher, rid, "undo", reason_text="[TEST] 시각 지우기").status_code == 200
    assert [n["body"] for n in notices(care_backend, rid) if n["kind"] == "care_undone"][-1] == (
        "선생님이 12:55 투약 완료를 되돌렸어요. 아직 투약 전이에요. 이유: [TEST] 시각 지우기"
    )
    plain = decide(client, teacher, rid, "complete")
    assert plain.status_code == 200, plain.text
    assert plain.json()["care"]["actual_time"] is None
    assert plain.json()["care"]["result_line"] == "투약 완료 처리했어요"
    assert [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"][-1] == "투약 완료"

    # 되돌린 뒤 보호자 수정·추가 글·취소도 깔끔하게 동작해요.
    assert decide(client, teacher, rid, "undo", reason_text="[TEST] 보호자 확인").status_code == 200
    patched = client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_dose": "3mL"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["care"]["actual_time"] is None
    msg = client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 3mL로 부탁드려요"})
    assert msg.status_code == 201, msg.text
    cancelled = client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["care"]["actual_time"] is None


@pytest.mark.parametrize("offset", [-2, 2])
def test_other_day_medication_actual_time_keeps_day_in_notice(
    client, parent, teacher, care_backend, offset,
):
    day = datetime.now(KST).date() + timedelta(days=offset)
    rid = create_med(client, parent, **({"care_date": str(day)} if offset > 0 else {}))
    if offset < 0:
        if care_backend == "mock":
            store.state().requests[UUID(rid)].care_date = day
        else:
            with transaction() as connection:
                connection.execute(text("UPDATE requests SET care_date=:day WHERE id=:id"), {"day": day, "id": rid})
    assert decide(client, teacher, rid, "confirm").status_code == 200
    if offset > 0:
        assert decide(client, teacher, rid, "complete", actual_time="12:40").status_code == 422
        return
    assert decide(client, teacher, rid, "complete", actual_time="12:40").status_code == 200
    assert [n["body"] for n in notices(care_backend, rid) if n["kind"] == "completed"] == [
        f"{day.month}월 {day.day}일 12:40 투약 완료",
    ]
