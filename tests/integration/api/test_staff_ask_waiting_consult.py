"""[TEST] 선생님 AI 묻기의 상담 대기 상태(보호자 선택·답변 대기·원장 확인·보류 등)와 권한 범위를 확인해요."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed, store
from app.modules.documents.tools import STAFF_TASKS
from tests.integration.api.helpers import BASE


@pytest.fixture(params=["mock", "db"])
def ask_waiting_backend(request, monkeypatch, _reset_store):
    mode = request.param
    if mode == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.accounts import accounts, refresh_tokens
        from app.modules.cards import card_views, cards
        from app.modules.consents import consents
        from app.modules.consultations import cancellation, reminders, video
        from app.modules.memories import memories
        from app.modules.notifications import notifications
        from app.modules.requests import requests as reqs
    else:
        from app.mock import (
            accounts, card_views, cards, consents, consultation_cancellation as cancellation,
            consultation_reminders as reminders, consultation_video as video,
            memories, notifications, refresh_tokens, request_actions as reqs,
        )
        users = store
    for name, module in dict(
        users=users, accounts=accounts, refresh_tokens=refresh_tokens,
        cards=cards, card_views=card_views, consents=consents,
        request_actions=reqs, memories=memories, notifications=notifications,
        consultation_cancellation=cancellation, consultation_reminders=reminders,
        consultation_video=video,
    ).items():
        monkeypatch.setattr(backend, name, module)
    return mode


def _consult_items(client, headers):
    r = client.get(f"{BASE}/requests?type=consultation&size=100", headers=headers)
    assert r.status_code == 200, r.text
    return {item["id"]: item for item in r.json()["items"]}


def _create_consult(client, parent_headers, child_id=seed.CHILD, body="[TEST] 상담 요청"):
    r = client.post(
        f"{BASE}/requests",
        headers=parent_headers,
        json={"client_request_id": str(uuid4()), "child_id": str(child_id), "type": "consultation", "body": body},
    )
    assert r.status_code == 202, r.text
    rid = r.json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent_headers).json()
    return rid, detail["consultation"]["slots"]


def _card_of(client, teacher_headers, rid):
    items = client.get(f"{BASE}/cards?size=100", headers=teacher_headers).json()["items"]
    return next(c for c in items if c["request_id"] == rid and c["kind"] != "director_report")


def test_waiting_state_covers_choosing_actionable_booked_and_scope(
    ask_waiting_backend, client, parent, parent_other, teacher, teacher_other, director
):
    # 1. 시간 후보를 보내고 보호자가 고르는 중(needs_info + proposed) -> choosing_slots
    rid, slots = _create_consult(client, parent, seed.CHILD, "[TEST] 가온 친구 관계 상담")
    assert slots, "[TEST] 상담 시간 후보가 제안돼야 해요"
    row = _consult_items(client, teacher)[rid]
    assert row["status"] == "needs_info"
    assert row.get("waiting_state") == "choosing_slots"
    # 다른 반 담임에게는 아예 보이지 않아야 해요.
    assert rid not in _consult_items(client, teacher_other)

    # 다른 반(햇님반) 아이 상담은 별빛반 담임에게 노출되면 안 돼요.
    other_rid, _ = _create_consult(client, parent_other, seed.CHILD_OTHER, "[TEST] 바다 상담")
    assert other_rid not in _consult_items(client, teacher)
    assert _consult_items(client, teacher_other)[other_rid].get("waiting_state") == "choosing_slots"

    # 2. 보호자가 시간을 고르면 선생님 차례(awaiting_review) -> waiting_state 생략(None)
    chosen = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slots[0]["id"]]})
    assert chosen.status_code == 200, chosen.text
    row = _consult_items(client, teacher)[rid]
    assert row["status"] == "awaiting_review"
    assert "waiting_state" not in row

    # 3. 원장님이 다른 선생님께 담당을 넘기면 옛 담임에게는 other_teacher, 새 담임에게는 할 일(None)
    card = _card_of(client, teacher, rid)
    reassigned = client.post(
        f"{BASE}/cards/{card['id']}/reassign",
        headers=director,
        json={"assignee_id": str(teacher_other and seed.TEACHER_OTHER), "reason": "[TEST] 담당 변경"},
    )
    assert reassigned.status_code == 200, reassigned.text
    old_teacher_row = _consult_items(client, teacher)[rid]
    assert old_teacher_row.get("waiting_state") == "other_teacher"
    assert old_teacher_row.get("waiting_card_id") == card["id"]
    new_teacher_row = _consult_items(client, teacher_other)[rid]
    assert "waiting_state" not in new_teacher_row

    # 다시 원래 담임에게 되돌린 뒤 확정하면(sent_or_booked) 기다리는 중이 아니에요.
    back = client.post(
        f"{BASE}/cards/{card['id']}/reassign",
        headers=director,
        json={"assignee_id": str(seed.TEACHER), "reason": "[TEST] 담당 복구"},
    )
    assert back.status_code == 200, back.text
    refreshed = _card_of(client, teacher, rid)
    slots_after = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"]
    picked = next((s for s in slots_after if s["status"] == "chosen_by_parent"), None)
    if picked is None:
        assert client.post(
            f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slots_after[0]["id"]]}
        ).status_code == 200
        picked = slots_after[0]
        refreshed = _card_of(client, teacher, rid)
    booked = client.post(
        f"{BASE}/cards/{refreshed['id']}/bookings",
        headers=teacher,
        json={"version": refreshed["version"], "slot_id": picked["id"]},
    )
    assert booked.status_code == 200, booked.text
    row = _consult_items(client, teacher)[rid]
    assert row["status"] == "sent_or_booked"
    assert "waiting_state" not in row


def test_waiting_state_covers_waiting_parent_escalated_on_hold_and_preparing(
    ask_waiting_backend, client, parent, teacher, director
):
    # 1. 선생님이 되물어서 보호자 답을 기다리는 상담(needs_info + proposed 슬롯 없음) -> waiting_parent
    rid_reply, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 되물은 상담")
    if ask_waiting_backend == "mock":
        for slot in store.slots_of_request(UUID(rid_reply)):
            slot.status = "discarded"
        for card in store.cards_of(UUID(rid_reply)):
            card.status = "done"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE consultation_slots SET status='discarded' WHERE card_id IN (SELECT id FROM cards WHERE request_id=:rid)"), {"rid": rid_reply})
            conn.execute(text("UPDATE cards SET status='done', closed_at=now() WHERE request_id=:rid"), {"rid": rid_reply})
    assert _consult_items(client, teacher)[rid_reply].get("waiting_state") == "waiting_parent"

    # 2. 원장님께 올린 상담(escalated) -> 담임에겐 director_review, 원장님에겐 본인 차례(생략)
    rid_esc, slots_esc = _create_consult(client, parent, seed.CHILD, "[TEST] 원장 보고 상담")
    assert client.post(f"{BASE}/requests/{rid_esc}/slot-choices", headers=parent, json={"slot_ids": [slots_esc[0]["id"]]}).status_code == 200
    card_esc = _card_of(client, teacher, rid_esc)
    esc = client.post(
        f"{BASE}/cards/{card_esc['id']}/decisions",
        headers=teacher,
        json={"version": card_esc["version"], "decision": "escalate", "reason_text": "[TEST] 원장님 확인 요청"},
    )
    assert esc.status_code == 200, esc.text
    assert _consult_items(client, teacher)[rid_esc].get("waiting_state") == "director_review"
    assert "waiting_state" not in _consult_items(client, director)[rid_esc]

    # 3. 보류해 둔 상담(on_hold) -> on_hold
    rid_hold, slots_hold = _create_consult(client, parent, seed.CHILD, "[TEST] 보류 상담")
    assert client.post(f"{BASE}/requests/{rid_hold}/slot-choices", headers=parent, json={"slot_ids": [slots_hold[0]["id"]]}).status_code == 200
    card_hold = _card_of(client, teacher, rid_hold)
    until = (datetime.now(KST).date() + timedelta(days=3)).isoformat()
    hold = client.post(
        f"{BASE}/cards/{card_hold['id']}/decisions",
        headers=teacher,
        json={"version": card_hold["version"], "decision": "hold", "reason_text": "[TEST] 확인 중", "hold_until": until},
    )
    assert hold.status_code == 200, hold.text
    hold_row = _consult_items(client, teacher)[rid_hold]
    assert hold_row.get("waiting_state") == "on_hold"
    assert hold_row.get("hold_until") == until

    # 4. 후보 고르는 중(received/assigned) & 미배정(classified) -> preparing_slots / assigning
    rid_prep, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 후보 고르는 중")
    rid_unassigned, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 미배정 상담")
    if ask_waiting_backend == "mock":
        store.state().requests[UUID(rid_prep)].status = "assigned"
        store.state().requests[UUID(rid_unassigned)].status = "classified"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET status='assigned' WHERE id=:rid"), {"rid": rid_prep})
            conn.execute(text("UPDATE requests SET status='classified' WHERE id=:rid"), {"rid": rid_unassigned})
    items = _consult_items(client, teacher)
    assert items[rid_prep].get("waiting_state") == "preparing_slots"
    assert items[rid_unassigned].get("waiting_state") == "assigning"


def test_waiting_state_respects_aide_ended_class_and_covers_inquiry(
    ask_waiting_backend, client, parent, teacher
):
    rid, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 보조 교사 비노출 상담")
    aide = {"Authorization": f"Bearer {client.post(f'{BASE}/auth/login', json={'login_id': 'teacher03', 'password': seed.DEMO_PASSWORD}).json()['access_token']}"}
    assert rid not in _consult_items(client, aide)

    # 일반 문의도 되물어 보호자 답 기다림(needs_info)과 원장 보고(escalated) 상태를 그대로 구분해요.
    created = client.post(
        f"{BASE}/requests",
        headers=parent,
        json={"client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "inquiry", "body": "[TEST] 준비물 문의"},
    )
    assert created.status_code == 202, created.text
    inq_id = created.json()["request"]["id"]
    if ask_waiting_backend == "mock":
        store.state().requests[UUID(inq_id)].status = "needs_info"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET status='needs_info' WHERE id=:id"), {"id": inq_id})
    inq_items = {r["id"]: r for r in client.get(f"{BASE}/requests?size=100", headers=teacher).json()["items"]}
    assert inq_items[inq_id].get("waiting_state") == "waiting_parent"

    if ask_waiting_backend == "db":
        with transaction() as conn:
            conn.execute(text("UPDATE classroom_staff SET valid_to=CURRENT_DATE-1 WHERE user_id=:user"), {"user": seed.TEACHER})
            conn.execute(text("UPDATE cards SET assignee_id=NULL WHERE request_id=:rid"), {"rid": rid})
        assert rid not in _consult_items(client, teacher)


def test_staff_task_descriptions_reflect_waiting_states():
    assert "기다리는" in STAFF_TASKS["consult"]
    assert "기다리는" in STAFF_TASKS["left"] or "기다리" in STAFF_TASKS["left"]


def test_uncertain_consultation_after_parent_choice_is_in_uncertain_bucket_and_bookable(
    ask_waiting_backend, client, parent, teacher
):
    rid, slots = _create_consult(client, parent, seed.CHILD, "[TEST] 판단 필요 상담")
    if ask_waiting_backend == "mock":
        store.state().requests[UUID(rid)].risk_level = "uncertain"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET risk_level='uncertain' WHERE id=:rid"), {"rid": rid})

    assert _consult_items(client, teacher)[rid].get("waiting_state") == "choosing_slots"

    chosen = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slots[0]["id"]]})
    assert chosen.status_code == 200, chosen.text
    row = _consult_items(client, teacher)[rid]
    assert row["status"] == "awaiting_review"
    assert "waiting_state" not in row

    needs_review = client.get(f"{BASE}/cards?filter=needs_review&size=100", headers=teacher).json()["items"]
    uncertain = client.get(f"{BASE}/cards?filter=uncertain&size=100", headers=teacher).json()["items"]
    assert not any(c["request_id"] == rid and c["kind"] == "consult_slots" for c in needs_review)
    slot_card = next(c for c in uncertain if c["request_id"] == rid and c["kind"] == "consult_slots")

    booked = client.post(
        f"{BASE}/cards/{slot_card['id']}/bookings",
        headers=teacher,
        json={"version": slot_card["version"], "slot_id": slots[0]["id"]},
    )
    assert booked.status_code == 200, booked.text


def test_needs_info_consultation_unassigned_after_handover_is_assigning(
    ask_waiting_backend, client, parent, director, monkeypatch
):
    if ask_waiting_backend == "db":
        from app.modules.accounts import onboarding
    else:
        from app.mock import onboarding
    monkeypatch.setattr(backend, "onboarding", onboarding)

    rid, slots = _create_consult(client, parent, seed.CHILD, "[TEST] 담임 빠진 고르는 중 상담")
    assert slots

    add_aide = client.put(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/staff/{seed.TEACHER_AIDE}",
        headers=director,
        json={"is_homeroom": False},
    )
    assert add_aide.status_code == 200, add_aide.text
    remove_homeroom = client.delete(
        f"{BASE}/classrooms/{seed.CLASS_STAR}/staff/{seed.TEACHER}",
        headers=director,
    )
    assert remove_homeroom.status_code == 204, remove_homeroom.text

    aide = {"Authorization": f"Bearer {client.post(f'{BASE}/auth/login', json={'login_id': 'teacher03', 'password': seed.DEMO_PASSWORD}).json()['access_token']}"}
    row = _consult_items(client, aide)[rid]
    assert row["status"] == "needs_info"
    assert row.get("waiting_state") == "assigning"


def test_waiting_state_picks_matching_card_id_with_multiple_open_cards():
    from types import SimpleNamespace
    from app.core.request_rules import waiting_state

    teacher_user = SimpleNamespace(id=seed.TEACHER, role="teacher")
    c_reply, c_slots = uuid4(), uuid4()
    state, card_id = waiting_state(
        teacher_user,
        "consultation",
        "needs_info",
        [
            {"card_id": c_reply, "kind": "reply_draft", "status": "pending", "assignee_id": seed.TEACHER, "assignee_role": "teacher", "has_proposed": False},
            {"card_id": c_slots, "kind": "consult_slots", "status": "pending", "assignee_id": seed.TEACHER, "assignee_role": "teacher", "has_proposed": True},
        ],
    )
    assert (state, card_id) == ("choosing_slots", c_slots)

    c_other, c_dir = uuid4(), uuid4()
    state, card_id = waiting_state(
        teacher_user,
        "consultation",
        "awaiting_review",
        [
            {"card_id": c_other, "kind": "reply_draft", "status": "pending", "assignee_id": seed.TEACHER_OTHER, "assignee_role": "teacher", "has_proposed": False},
            {"card_id": c_dir, "kind": "consult_slots", "status": "pending", "assignee_id": seed.DIRECTOR, "assignee_role": "director", "has_proposed": False},
        ],
    )
    assert (state, card_id) == ("director_review", c_dir)


def test_closed_card_assignee_outside_class_does_not_leak_waiting_state(
    ask_waiting_backend, client, parent, teacher, teacher_other
):
    rid, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 닫힌 카드만 남은 타 반 교사")
    closed_id = uuid4()
    if ask_waiting_backend == "mock":
        store.state().cards[closed_id] = store.Card(
            id=closed_id,
            org_id=seed.ORG,
            request_id=UUID(rid),
            kind="reply_draft",
            status="rejected",
            assignee_id=seed.TEACHER_OTHER,
            closed_at=store.now(),
        )
    else:
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO cards (id, org_id, request_id, kind, status, assignee_id, closed_at)
                VALUES (:id, :org, :rid, 'reply_draft', 'rejected', :assignee, now())
            """), {"id": closed_id, "org": seed.ORG, "rid": rid, "assignee": seed.TEACHER_OTHER})

    assert _consult_items(client, teacher)[rid].get("waiting_state") == "choosing_slots"
    other_row = _consult_items(client, teacher_other)[rid]
    assert "waiting_state" not in other_row


def test_waiting_only_query_filters_closed_and_actionable_requests(
    ask_waiting_backend, client, parent, teacher
):
    rid_wait, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 대기 중 상담")
    rid_todo, slots_todo = _create_consult(client, parent, seed.CHILD, "[TEST] 할 일 상담")
    assert client.post(f"{BASE}/requests/{rid_todo}/slot-choices", headers=parent, json={"slot_ids": [slots_todo[0]["id"]]}).status_code == 200

    rid_booked, slots_booked = _create_consult(client, parent, seed.CHILD, "[TEST] 확정 상담")
    assert client.post(f"{BASE}/requests/{rid_booked}/slot-choices", headers=parent, json={"slot_ids": [slots_booked[0]["id"]]}).status_code == 200
    card_booked = _card_of(client, teacher, rid_booked)
    assert client.post(
        f"{BASE}/cards/{card_booked['id']}/bookings",
        headers=teacher,
        json={"version": card_booked["version"], "slot_id": slots_booked[0]["id"]},
    ).status_code == 200

    rid_closed, _ = _create_consult(client, parent, seed.CHILD, "[TEST] 취소된 상담")
    if ask_waiting_backend == "mock":
        store.state().requests[UUID(rid_closed)].status = "rejected"
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET status='rejected' WHERE id=:rid"), {"rid": rid_closed})

    res = client.get(f"{BASE}/requests?type=consultation&waiting_only=true&size=100", headers=teacher)
    assert res.status_code == 200, res.text
    body = res.json()
    ids = {item["id"] for item in body["items"]}
    assert rid_wait in ids
    assert {rid_todo, rid_booked, rid_closed}.isdisjoint(ids)
    assert body["total"] == len(body["items"])
    assert all(item.get("waiting_state") for item in body["items"])
    wait_item = next(item for item in body["items"] if item["id"] == rid_wait)
    assert wait_item.get("waiting_state") == "choosing_slots"
