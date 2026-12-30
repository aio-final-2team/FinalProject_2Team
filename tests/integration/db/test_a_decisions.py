"""[TEST] 접수·배정·검토를 실제로 연결하고 사람 버튼의 결과와 부작용을 검증한다."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.consultations import commands as schedule, ports
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Report, RoleResult, WorkItem
from app.modules.requests import commands as intake
from tests.integration.api.helpers import err
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import future_day

ORG = seed.ORG


def prepare(engine, kind="inquiry", count=1, question=False, urgent=False, **fields):
    # 20 실행기가 넘기는 입력과 결과를 실제 08·03·09·15 명령으로 저장한다. 설정은 legacy 그대로다.
    with engine.begin() as conn:
        req, _ = intake.intake(conn, users.get_user(seed.PARENT), design="a", type=kind,
                               child_id=seed.CHILD, body="[TEST] 문의", client_request_id=str(uuid4()), trace_id="[TEST]", **fields)
        rid = req["id"]
        until = datetime.now(KST) + timedelta(minutes=1)
        start = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid"), dict(rid=rid))
        items = tuple(WorkItem(n, kind) for n in range(count))
        keys = store.register_items(conn, ORG, store.claim(conn, ORG, start, until), items)
        ids = []
        for key, item in zip(keys, items, strict=True):
            result = RoleResult(item, reports=(Report("[TEST] 긴급"),) if urgent else ())
            store.complete(conn, ORG, store.claim(conn, ORG, key, until), result)
            if urgent:
                intake.reclassify_risk(conn, ORG, rid, "urgent", "child_safety")
                cards.save_review(conn, ORG, key, CardDraft("director_report", "human", {"summary": "[TEST] 긴급"}))
                cid = cards.reviews(conn, ORG, key)[0]["card_id"]
            elif question:
                cards.save_review(conn, ORG, key, CardDraft("needs_info", kind, {"text": "[TEST] 다른 희망일은요?"}))
                cid = cards.reviews(conn, ORG, key)[0]["card_id"]
            elif kind == "consultation":
                candidates = ports.available(conn, ORG, req, seed.TEACHER, future_day(), {})
                draft = CardDraft("consult_slots", kind, {"slots": candidates})
                cid = schedule.save_proposal(conn, ORG, key, draft)
            else:
                cid = cards.save_card(conn, ORG, key, CardDraft("reply_draft", kind, {"text": f"[TEST] 답 {item.seq}"}))
            ids.append(cid)
        status = "needs_info" if kind == "consultation" else "awaiting_review"
        intake.set_status(conn, req, "escalated" if urgent else status, action="drafted", card=cards.get_card(conn, ORG, cid))
        return rid, ids, keys


def decide(client, cid, choice="approve", version=1, actor=seed.TEACHER, **kwargs):
    return client.post(f"{BASE}/cards/{cid}/decisions", headers=auth(actor),
                       json=dict(decision=choice, version=version, **kwargs))


def test_version_and_duplicate_button_send_once(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db)
    err(decide(db_client, cid, version=3), 409, "CARD_VERSION_CONFLICT")
    assert decide(db_client, cid).status_code == 200
    err(decide(db_client, cid), 409, "ALREADY_DECIDED")
    with seeded_db.connect() as conn:
        assert len(intake.messages(conn, ORG, rid)) == 2
        assert conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=cid)) == 1
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE card_id=:id AND kind='sent_or_booked'"),
                           dict(id=cid)) == 1


def test_only_the_held_item_is_blocked_and_release_does_not_send(db_client, seeded_db):
    rid, (first, second), (key, _) = prepare(seeded_db, count=2)
    with seeded_db.begin() as conn:
        hold = store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 확인"))
    err(decide(db_client, first), 409, "INVALID_TRANSITION")
    assert decide(db_client, second).json()["request"]["status"] == "awaiting_review"
    with seeded_db.begin() as conn:
        store.release_hold(conn, ORG, hold, seed.DIRECTOR)
    with seeded_db.connect() as conn:
        assert [m["body"] for m in intake.messages(conn, ORG, rid)] == ["[TEST] 문의", "[TEST] 답 1"]
        assert not conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=first))
    assert decide(db_client, first).json()["request"]["status"] == "sent_or_booked"
    with seeded_db.connect() as conn:
        assert [m["body"] for m in intake.messages(conn, ORG, rid)][-2:] == ["[TEST] 답 1", "[TEST] 답 0"]


def test_reply_without_evidence_can_be_declined(db_client, seeded_db):
    """자료에서 근거를 찾지 못한 글도 선생님이 까닭을 적어 거절하면 보호자에게 그 까닭이 가고 글이 끝나요."""
    rid, (cid,), (key,) = prepare(seeded_db)
    with seeded_db.begin() as conn:
        store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 확인"))
    result = decide(db_client, cid, "dismiss", reason_code="other", reason_text="[TEST] 원에서 다루지 않는 일이에요")
    assert result.status_code == 200, result.text
    assert result.json()["request"]["status"] == "rejected"
    seen = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert seen["request"]["status"] == "rejected" and "[TEST] 원에서 다루지 않는 일이에요" in str(seen["rejection"])
    assert decide(db_client, cid, "dismiss", version=2, reason_code="other", reason_text="[TEST] 다시").status_code == 409


def test_new_parent_message_invalidates_old_input(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db)
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": "[TEST] 추가"})
    assert response.status_code == 201
    err(decide(db_client, cid), 409, "CARD_VERSION_CONFLICT")


def test_reclassification_releases_only_risk_and_never_sends(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db, "complaint")
    with seeded_db.begin() as conn:
        intake.reclassify_risk(conn, ORG, rid, "uncertain", None)
        store.add_hold(conn, ORG, key, Hold(HoldCode.RISK, "[TEST] 확인 필요"))
        gap = store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 미확인"))
    url = f"{BASE}/cards/{cid}/reclassify"
    data = dict(version=1, risk_level="normal", reason="[TEST] 확인")
    assert db_client.post(url, headers=auth(seed.TEACHER), json=data).status_code == 200
    with seeded_db.begin() as conn:  # 근거 보류는 위험을 정해도 남아요
        store.release_hold(conn, ORG, gap, seed.DIRECTOR)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE dispatch_id=:key AND code='H6'"),
                           dict(key=key)) == seed.TEACHER
        assert len(intake.messages(conn, ORG, rid)) == 1
    assert decide(db_client, cid, version=2).status_code == 200


def test_director_absent_waits_for_redelivery(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE org_id=:org AND role='director'"), dict(org=ORG))
    response = decide(db_client, cid, "escalate").json()
    assert response["next_card_id"] is None and response["request"]["status"] == "escalated"
    with seeded_db.begin() as conn:
        row = next(r for r in cards.reviews(conn, ORG, key) if r["kind"] == "director_report")
        assert row["status"] == "unassigned" and row["card_id"] is None
        conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.DIRECTOR))
        for _ in range(2):
            assert cards.save_review(conn, ORG, key, CardDraft(row["kind"], row["purpose"], row["payload"])) == row["id"]
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id AND kind='director_report'"),
                           dict(id=rid)) == 1
        assert len(intake.messages(conn, ORG, rid)) == 1


def test_instruction_reassign_and_rejection_follow_one_item(db_client, seeded_db):
    rid, (first, second), (key, _) = prepare(seeded_db, count=2)
    report = decide(db_client, first, "escalate").json()["next_card_id"]
    response = db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 다시 확인"))
    assert response.status_code == 200, response.text
    for cid, expected in [(first, True), (second, False)]:
        detail = db_client.get(f"{BASE}/cards/{cid}", headers=auth(seed.TEACHER)).json()
        assert bool(detail["director_instruction"]) is expected
    assert db_client.post(f"{BASE}/cards/{first}/reassign", headers=auth(seed.DIRECTOR),
                          json=dict(assignee_id=str(seed.TEACHER_OTHER), reason="[TEST] 인계")).status_code == 200
    response = decide(db_client, first, "reject", version=3, actor=seed.TEACHER_OTHER, reason_code="tone")
    new = UUID(response.json()["next_card_id"])
    with seeded_db.connect() as conn:
        row = next(r for r in cards.reviews(conn, ORG, key) if r["kind"] == "reply_draft")
        assert row["card_id"] == new != first and row["assignee_id"] == seed.TEACHER_OTHER
        assert len(intake.messages(conn, ORG, rid)) == 1
    err(decide(db_client, new, actor=seed.TEACHER_OTHER), 409, "INVALID_TRANSITION")
    assert decide(db_client, new, "edit_approve", actor=seed.TEACHER_OTHER, edited_content={"text": "[TEST] 새 답"}).is_success


@pytest.mark.parametrize("action", ["instructions", "reclassify"])
def test_urgent_report_only_opens_blank_reply(db_client, seeded_db, action):
    rid, (report,), (key,) = prepare(seeded_db, "complaint", urgent=True)
    data = dict(instruction="[TEST] 직접 작성") if action == "instructions" else dict(risk_level="normal", reason="[TEST] 확인")
    response = db_client.post(f"{BASE}/cards/{report}/{action}", headers=auth(seed.DIRECTOR), json=dict(version=1, **data))
    assert response.status_code == 200, response.text
    with seeded_db.connect() as conn:
        reply = next(r for r in cards.reviews(conn, ORG, key) if r["kind"] == "reply_draft")
        cid = reply["card_id"]
        assert cards.get_card(conn, ORG, cid)["draft"]["text"] == ""
        assert len(intake.messages(conn, ORG, rid)) == 1
    err(decide(db_client, cid), 409, "INVALID_TRANSITION")
    assert decide(db_client, cid, "edit_approve", edited_content={"text": "[TEST] 직접 회신"}).status_code == 200


def test_question_stays_needs_info_without_booking(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "consultation", question=True)
    assert decide(db_client, cid).json()["request"]["status"] == "needs_info"
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert detail["messages"][-1]["body"] == "[TEST] 다른 희망일은요?"
    assert detail["consultation"] == {"booking": None, "slots": [], "requested_mode": None, "cancellations": [], "off_wish": False,
                                      "open_hours": {"opens": "09:00", "closes": "18:00"}, "outside_hours": False,
                                      "asked_teacher": False, "question": None, "wishes": []}
    assert detail["request"]["status"] == "needs_info"


def test_requested_video_uses_busy_room_and_books_video(db_client, seeded_db):
    from tests.integration.api.test_consultation_reminders import booking as occupy

    rid, (cid,), _ = prepare(seeded_db, "consultation", consult_mode="video")
    parent = auth(seed.PARENT)
    slot = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"][0]
    occupy(SimpleNamespace(engine=seeded_db), datetime.fromisoformat(slot["period"]["start"]), teacher=seed.TEACHER_OTHER)
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent,
                          json=dict(slot_ids=[slot["id"]])).status_code == 200
    result = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER),
                            json=dict(version=1, slot_id=slot["id"]))
    assert result.status_code == 200, result.text
    assert result.json()["booking"]["mode"] == "video"
    # 확정한 담임이 바로 상담을 열어도 준비가 있어야 해요. 주기 점검을 기다리지 않아요.
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT status FROM agent_dispatch WHERE source_kind='consult_prep' AND source_id=:id"),
                            dict(id=result.json()["booking"]["id"])).scalars().all()
    assert rows == ["done", "done"]


@pytest.mark.parametrize("expired", [False, True])
def test_slot_choice_and_human_booking(db_client, seeded_db, expired, monkeypatch):
    rid, (cid,), (key,) = prepare(seeded_db, "consultation")
    url = f"{BASE}/requests/{rid}/slot-choices"
    calls = []
    for name in ("repropose_slots", "choose_slots", "book_slot"):
        def spy(*args, method=getattr(schedule, name)):
            calls.append(method.__name__)
            return method(*args)
        monkeypatch.setattr(schedule, name, spy)
    parent = auth(seed.PARENT)
    fresh = db_client.post(url, headers=parent, json=dict(none_fit=True, preferred_times="[TEST] 오후"))
    slot = fresh.json()["slots"][0]["id"]
    choice = db_client.post(url, headers=parent, json=dict(slot_ids=[slot]))
    assert choice.json()["slots"] == [dict(id=slot, status="chosen_by_parent")]
    assert choice.json()["request"]["status"] == "awaiting_review"
    booking = f"{BASE}/cards/{cid}/bookings"
    data = dict(version=1, slot_id=slot)
    with seeded_db.begin() as conn:
        hold = store.add_hold(conn, ORG, key, Hold(HoldCode.TOOL_FAILURE, "[TEST] 확인 중"))
    err(db_client.post(booking, headers=auth(seed.TEACHER), json=data), 409, "INVALID_TRANSITION")
    with seeded_db.begin() as conn:
        store.release_hold(conn, ORG, hold, seed.DIRECTOR)
        if expired:
            conn.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '25 hours' WHERE id=:id"), dict(id=slot))
    result = db_client.post(booking, headers=auth(seed.TEACHER), json=data)
    assert calls[:2] == ["repropose_slots", "choose_slots"]
    if expired:
        err(result, 409, "SLOT_NOT_CHOSEN")
        saved = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()
        assert saved["request"]["status"] == "needs_info" and not saved["consultation"]["booking"]
    else:
        assert calls[2:] == ["book_slot"]
        assert result.json()["request"]["status"] == "sent_or_booked"
        err(db_client.post(booking, headers=auth(seed.TEACHER), json=data), 409, "ALREADY_DECIDED")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=cid)) == int(not expired)
        assert conn.scalar(text("SELECT count(*) FROM consultation_bookings WHERE request_id=:id"), dict(id=rid)) == int(not expired)


def test_rejected_consultation_refills_without_model_under_lock(db_client, seeded_db, monkeypatch):
    from app.modules.consultations import slots

    rid, (cid,), (key,) = prepare(seeded_db, "consultation")
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id"), dict(id=cid))
    choice = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[slot]))
    assert choice.status_code == 200
    monkeypatch.setattr(slots, "read_preference", lambda *_: pytest.fail("[TEST] 잠금 중 희망일 해석"))
    result = decide(db_client, cid, "reject", reason_code="slot_unavailable")
    assert result.status_code == 200, result.text
    new = UUID(result.json()["next_card_id"])
    with seeded_db.connect() as conn:
        assert new != cid and cards.reviews(conn, ORG, key)[0]["card_id"] == new
        assert conn.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), dict(id=slot)) == "discarded"
        assert conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                           dict(id=new)) == 3
        assert intake.get_request(conn, ORG, rid)["status"] == "needs_info"
