"""[TEST] 담임 확인·수정·덧붙이기·취소·거절·되돌림·다른 날 흐름에서 알림장 돌봄 줄 동기화 통합 시험."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import notes, notifications, request_actions, seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_note_v05 import saved_content, stored


def create(client, parent, kind="medication", **extra):
    payload = {"client_request_id": str(uuid4()), "type": kind, "child_id": str(seed.CHILD),
               "body": "[TEST] 보호자가 적은 원문 2mL\n점심 뒤 1회"}
    if kind == "medication":
        payload.update(medication_name="[TEST] 시럽", medication_dose="2mL", medication_time="점심 뒤")
    if kind == "pickup":
        payload["pickup_guardian_id"] = str(seed.PARENT)
    return client.post(BASE + "/requests", headers=parent, json={**payload, **extra})


def decide(client, actor, rid, decision="confirm", **extra):
    detail = client.get(f"{BASE}/requests/{rid}", headers=actor).json()
    version = (detail.get("care") or {}).get("version", 1)
    care = detail.get("care") or {}
    if decision in ("confirm", "complete") and (care.get("unregistered_pickup") or care.get("pickup_recheck")):
        extra.setdefault("pickup_check", "guardian_call" if decision == "confirm" else "id_checked")
    return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=actor,
                       json={"decision": decision, "version": version, **extra})


@pytest.fixture(autouse=True, params=["mock", "db"])
def note_care_backend(request, monkeypatch):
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


def _draft_day(client, teacher, day):
    res = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR),
        "note_date": day,
        "activities": "[TEST] 블록 놀이",
        "supplies": "수건",
    })
    assert res.status_code == 202, res.text


def _child_note(client, teacher, day):
    res = client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": day,
        "classroom_id": str(seed.CLASS_STAR),
    })
    assert res.status_code == 200, res.text
    return next(n for n in res.json()["items"] if n["child_id"] == str(seed.CHILD))


def _confirm_note(client, teacher, note):
    res = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
        "confirm": True,
        "resolved_checks": [c["id"] for c in note["open_checks"]],
    })
    assert res.status_code == 200, res.text
    return res.json()["note"]


def _line_of(note, rid):
    return [item for item in note["content"]["items"] if item["source"].get("request_id") == rid]


def test_relation_only_pickup_never_says_checking_even_before_or_after_confirm(
        client, parent, teacher, note_care_backend):
    day = store.now().date().isoformat()
    rid = create(
        client, parent, "pickup",
        pickup_guardian_id=None, pickup_name=None, pickup_relation="할머니", pickup_time="16:00",
        body="[TEST] 오늘 4시에 할머니가 데리러 가요",
    ).json()["request"]["id"]
    _draft_day(client, teacher, day)
    before = _child_note(client, teacher, day)
    [line_before] = _line_of(before, rid)
    assert line_before["value"] == "할머니 오후 4시 인계 요청이 있었어요"
    assert line_before["request_status"] == "received"
    assert "확인하고 있어요" not in line_before["value"]

    assert decide(client, teacher, rid, "confirm").status_code == 200
    after_confirm = _child_note(client, teacher, day)
    [line_confirmed] = _line_of(after_confirm, rid)
    assert line_confirmed["value"] == "할머니 오후 4시 인계 요청이 있었어요"
    assert line_confirmed["request_status"] == "assigned"

    done = decide(client, teacher, rid, "complete", result_line="[TEST] 할머니께 인계했어요")
    assert done.status_code == 200, done.text
    after_done = _child_note(client, teacher, day)
    [line_done] = _line_of(after_done, rid)
    assert line_done["value"] == "할머니 오후 4시 인계 요청이 있었어요 — [TEST] 할머니께 인계했어요"
    assert line_done["request_status"] == "completed"


@pytest.mark.parametrize("kind,extra,before_text,after_confirm_text", [
    ("pickup", {"pickup_guardian_id": None, "pickup_name": None, "pickup_relation": None, "pickup_time": "16:00"},
     "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요. 희망 시각은 오후 4시예요.",
     "하원 요청을 선생님이 확인했어요. 희망 시각은 오후 4시예요."),
    ("medication", {"medication_name": None, "medication_dose": None, "medication_time": None},
     "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요.",
     "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"),
])
def test_confirm_after_draft_updates_unsent_note_and_preserves_original(
        client, parent, teacher, note_care_backend, kind, extra, before_text, after_confirm_text):
    day = store.now().date().isoformat()
    rid = create(client, parent, kind, **extra).json()["request"]["id"]
    _draft_day(client, teacher, day)
    before = _child_note(client, teacher, day)
    _confirm_note(client, teacher, before)
    original = stored(note_care_backend, before["id"])["ai_original"]

    [line_before] = _line_of(before, rid)
    assert line_before["value"] == before_text

    assert decide(client, teacher, rid, "confirm").status_code == 200
    after = _child_note(client, teacher, day)
    [line_after] = _line_of(after, rid)
    assert line_after["value"] == after_confirm_text
    assert line_after["request_status"] == "assigned"
    assert after["status"] == "needs_check" and after["confirmed_at"] is None
    [check] = [c for c in after["open_checks"] if c.get("request_id") == rid]
    assert check["problem"] == "선생님 확인이 줄에 반영됐어요."
    assert check["sentence"] == after_confirm_text
    assert stored(note_care_backend, before["id"])["ai_original"] == original


@pytest.mark.parametrize("kind,extra,before_text", [
    ("pickup", {"pickup_guardian_id": None, "pickup_name": None, "pickup_relation": None, "pickup_time": "16:00"},
     "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요. 희망 시각은 오후 4시예요."),
    ("medication", {"medication_name": None, "medication_dose": None, "medication_time": None},
     "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
])
def test_confirm_after_send_keeps_saved_content_and_updates_status_only(
        client, parent, teacher, note_care_backend, kind, extra, before_text):
    day = store.now().date().isoformat()
    rid = create(client, parent, kind, **extra).json()["request"]["id"]
    _draft_day(client, teacher, day)
    notes = client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": day, "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    for note in notes:
        _confirm_note(client, teacher, note)
    assert client.post(BASE + "/daily-notes/send", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": day}).status_code == 200

    before = _child_note(client, teacher, day)
    assert decide(client, teacher, rid, "confirm").status_code == 200
    after = _child_note(client, teacher, day)
    assert saved_content(after["content"]) == saved_content(before["content"])
    [line] = _line_of(after, rid)
    assert line["value"] == before_text
    assert line["request_status"] == "assigned"
    assert after["status"] == "sent"


def test_ready_note_with_complete_care_stays_ready_on_confirm(client, parent, teacher, note_care_backend):
    day = store.now().date().isoformat()
    rid = create(client, parent, "pickup", pickup_guardian_id=str(seed.PARENT), pickup_time="16:00").json()["request"]["id"]
    _draft_day(client, teacher, day)
    ready = _confirm_note(client, teacher, _child_note(client, teacher, day))
    assert ready["status"] == "ready"

    assert decide(client, teacher, rid, "confirm", pickup_guardian_id=str(seed.PARENT)).status_code == 200
    after = _child_note(client, teacher, day)
    assert after["status"] == "ready"
    assert after["confirmed_at"] is not None
    assert after["open_checks"] == []


def test_pickup_update_message_cancel_reject_undo_and_other_day(client, parent, teacher, note_care_backend):
    day = store.now().date().isoformat()
    tomorrow = (store.now().date() + timedelta(days=1)).isoformat()

    # 1. 다른 날(어제 만든 요청 또는 내일 care_date) 확인: mock의 _day_requests와 legacy DB는 created_at 기준이라
    # 다른 날 만든 요청으로 오늘 알림장에 영향이 없는지 확인한다.
    other_res = create(
        client, parent, "pickup",
        pickup_guardian_id=None, pickup_name=None, pickup_relation="삼촌", care_date=tomorrow,
    )
    assert other_res.status_code == 202, other_res.text
    other_rid = other_res.json()["request"]["id"]
    if note_care_backend == "mock":
        store.state().requests[UUID(other_rid)].created_at -= timedelta(days=1)
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET created_at=created_at - interval '1 day' WHERE id=:id"),
                         {"id": other_rid})
    _draft_day(client, teacher, day)
    assert _line_of(_child_note(client, teacher, day), other_rid) == []
    assert decide(client, teacher, other_rid, "confirm").status_code == 200
    assert _line_of(_child_note(client, teacher, day), other_rid) == []

    # 2. 오늘 이름·관계 없는 하원: 확인 -> 시각 수정(확인 풀림) -> 관계 입력 -> 추가 글 -> 취소
    rid = create(
        client, parent, "pickup",
        pickup_guardian_id=None, pickup_name=None, pickup_relation=None, pickup_time="16:00",
    ).json()["request"]["id"]
    # 초안 뒤 접수된 요청이 줄로 들어감
    assert decide(client, teacher, rid, "confirm").status_code == 200
    [line] = _line_of(_child_note(client, teacher, day), rid)
    assert line["value"] == "하원 요청을 선생님이 확인했어요. 희망 시각은 오후 4시예요."

    # 시각 바꾸기 -> 확인 풀리고 확인 전 문구로 복귀
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
    assert client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                        json={"version": detail["version"], "pickup_time": "17:00"}).status_code == 200
    [line] = _line_of(_child_note(client, teacher, day), rid)
    assert line["value"] == "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요. 희망 시각은 오후 5시예요."

    # 관계 '할머니' 추가 -> 관계 기반 문구
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
    assert client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                        json={"version": detail["version"], "pickup_relation": "할머니"}).status_code == 200
    [line] = _line_of(_child_note(client, teacher, day), rid)
    assert line["value"] == "할머니 오후 5시 인계 요청이 있었어요"

    # 다시 확인 -> 추가 글 -> 확인 풀리고 확인 항목 생성
    assert decide(client, teacher, rid, "confirm").status_code == 200
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=parent,
                       json={"body": "[TEST] 할머니가 5분 늦으실 것 같아요"}).status_code == 201
    note_msg = _child_note(client, teacher, day)
    [check_msg] = [c for c in note_msg["open_checks"] if c.get("request_id") == rid]
    assert check_msg["problem"] == "보호자가 요청에 글을 더 남겼어요."

    # 취소 -> 알림장 줄과 확인 제거
    assert client.post(f"{BASE}/requests/{rid}/cancel", headers=parent).status_code == 200
    note_cancelled = _child_note(client, teacher, day)
    assert _line_of(note_cancelled, rid) == []
    assert [c for c in note_cancelled["open_checks"] if c.get("request_id") == rid] == []

    # 3. 거절 -> 알림장 줄 제거
    rej_rid = create(
        client, parent, "pickup",
        pickup_guardian_id=None, pickup_name=None, pickup_relation=None, pickup_time="15:00",
    ).json()["request"]["id"]
    assert len(_line_of(_child_note(client, teacher, day), rej_rid)) == 1
    assert decide(client, teacher, rej_rid, "reject", reason_text="[TEST] 거절 테스트").status_code == 200
    assert _line_of(_child_note(client, teacher, day), rej_rid) == []

    # 4. 칸 빈 투약: 확인 -> 완료 -> 되돌리기
    med_rid = create(
        client, parent, "medication",
        medication_name=None, medication_dose=None, medication_time=None,
    ).json()["request"]["id"]
    assert decide(client, teacher, med_rid, "confirm").status_code == 200
    [med_line] = _line_of(_child_note(client, teacher, day), med_rid)
    assert med_line["value"] == "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"

    assert decide(client, teacher, med_rid, "complete", result_line="[TEST] 13시에 투약했어요").status_code == 200
    [med_done] = _line_of(_child_note(client, teacher, day), med_rid)
    assert med_done["value"] == "투약 요청을 선생님이 확인했어요. — [TEST] 13시에 투약했어요"

    assert decide(client, teacher, med_rid, "undo", reason_text="[TEST] 잘못 눌렀어요").status_code == 200
    [med_undone] = _line_of(_child_note(client, teacher, day), med_rid)
    assert med_undone["value"] == "투약 요청을 선생님이 확인했어요. (아직 투약 완료 표시 전이에요)"
    assert "13시에 투약했어요" not in med_undone["value"]
