"""[TEST] 상담·접수·카드의 시작 경로별 회귀 시험."""

from db.seeds.pii import seed_event_query
from db.seeds.pii import fixture_event_rows, seed_text


import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_consultations import prepare_chosen


def reassign(client, cid):
    result = client.post(f"{BASE}/cards/{cid}/reassign", headers=auth(seed.DIRECTOR),
                         json=dict(assignee_id=str(seed.TEACHER_OTHER), reason="[TEST] 인계"))
    assert result.status_code == 200, result.text


def test_legacy_reassign_ignores_new_teacher_preferences(db_client, seeded_db):
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM staff_busy_blocks"))
        conn.execute(seed_text(conn, """
            INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
            VALUES (:org,:owner,'slot_unavailable',:_pii_rule_text,CAST(:_pii_rule_json AS jsonb),'active')
        """, writes={'_pii_rule_text': 'memory_rules.rule_text', '_pii_rule_json': 'memory_rules.rule_json'}, defaults={'_pii_rule_text': '[TEST] 오후부터', '_pii_rule_json': '{"after": "16:00"}'}), dict(org=seed.ORG, owner=seed.TEACHER_OTHER))
    rid, cid, slot = prepare_chosen(db_client)
    reassign(db_client, cid)
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT teacher_id,status FROM consultation_slots WHERE id=:id"),
                            dict(id=slot["id"])).one() == (seed.TEACHER_OTHER, "chosen_by_parent")
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "awaiting_review"


def test_legacy_redraft_keeps_attempts_and_document_event(db_client, seeded_db):
    from app.modules.documents import reply_service
    from app.modules.requests import commands
    from tests.integration.db.test_cards import create

    rid, cid = create(db_client, "inquiry")
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        card = conn.execute(seed_text(conn, """
            UPDATE cards SET check_attempts=2,draft=CAST(:_pii_draft AS jsonb)
            WHERE id=:cid RETURNING *
        """, reads=('cards.check_result', 'cards.draft'), writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"previous_text": "[TEST] 이전", "text": ""}'}), dict(cid=cid)).mappings().one()
        result = dict(text="[TEST] 새 답", no_evidence=False, conflict=False, evidence=[])
        saved = reply_service.replace_reopened(conn, req, card, result)
        event = conn.execute(seed_event_query(conn, """
            SELECT agent_name,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE card_id=:cid AND action='drafted' ORDER BY id DESC LIMIT 1
        """), dict(cid=cid)).one()
        assert (saved["check_attempts"], event.agent_name, event.detail.get("redraft")) == (2, "document", True)
        assert "card_version" not in event.detail
        assert saved["version"] == card["version"] + 1


def test_legacy_reminder_uses_booking_request(seeded_db, monkeypatch):
    from types import SimpleNamespace

    from app.modules.consultations import reminders
    from tests.integration.api.test_consultation_reminders import NOW, booking

    ctx = SimpleNamespace(engine=seeded_db)
    bid, rid = booking(ctx)
    _, other = booking(ctx, NOW.replace(hour=15))
    with seeded_db.begin() as conn:
        conn.execute(text("""
            WITH card AS (
                INSERT INTO cards(org_id,request_id,kind,status)
                VALUES (:org,:other,'consult_slots','done') RETURNING id
            ), slot AS (
                INSERT INTO consultation_slots(org_id,card_id,teacher_id,room_id,period,rank,status)
                SELECT org_id,card.id,teacher_id,room_id,period,1,'confirmed'
                FROM consultation_bookings b CROSS JOIN card WHERE b.id=:bid RETURNING id
            )
            UPDATE consultation_bookings SET slot_id=(SELECT id FROM slot) WHERE id=:bid
        """), dict(org=seed.ORG, other=other, bid=bid))
    with monkeypatch.context() as patch:
        patch.setattr("app.modules.orchestration.store.started_design", lambda *args: "a")
        assert reminders.sweep_consultation_notifications(NOW) == 0
    assert reminders.sweep_consultation_notifications(NOW) == 1
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT request_id FROM notifications WHERE kind='consultation_ending'")) == rid


def test_legacy_inactive_teacher_cannot_decide_after_lock(db_client, seeded_db, monkeypatch):
    from app.modules.cards import cards
    from tests.integration.db.test_cards import create

    _, cid = create(db_client, "inquiry")
    original = cards._lock

    def deactivate(conn, rid):
        with seeded_db.begin() as other:
            other.execute(text("UPDATE users SET is_active=false WHERE id=:teacher"), dict(teacher=seed.TEACHER))
        return original(conn, rid)

    monkeypatch.setattr(cards, "_lock", deactivate)
    result = db_client.post(f"{BASE}/cards/{cid}/decisions", headers=auth(seed.TEACHER),
                            json=dict(version=1, decision="edit_approve", edited_content={"text": "[TEST] 답"}))
    assert result.status_code == 403, result.text
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:cid"), dict(cid=cid))


def test_legacy_conversation_uses_message_time_then_id(db_client, seeded_db):
    from app.modules.requests import commands, redraft
    from tests.integration.db.test_cards import create

    rid, _ = create(db_client, "inquiry")
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        first, = commands.messages(conn, seed.ORG, rid)
        last_id = conn.scalar(seed_text(conn, """
            INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body,created_at)
            VALUES (:org,:rid,'user',:user,:_pii_body,:at - interval '1 day') RETURNING id
        """, writes={'_pii_body': 'request_messages.body'}, defaults={'_pii_body': '[TEST] 앞선 시각'}), dict(org=seed.ORG, rid=rid, user=seed.PARENT, at=first["created_at"]))
        dialogue, last_at = redraft.conversation(conn, req)
        assert dialogue == f"보호자: [TEST] 앞선 시각\n보호자: {first['body']}"
        assert last_at == first["created_at"]
        assert redraft.conversation(conn, req, input_version=last_id)[0] == f"{first['body']}\n[TEST] 앞선 시각"


def test_legacy_multiple_choices_have_individual_timestamps(db_client, seeded_db):
    from tests.integration.db.test_cards import create

    rid, cid = create(db_client, "consultation")
    with seeded_db.connect() as conn:
        ids = conn.scalars(text("SELECT id FROM consultation_slots WHERE card_id=:id ORDER BY rank LIMIT 2"),
                           dict(id=cid)).all()
    assert len(ids) == 2
    result = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=ids))
    assert result.status_code == 200, result.text
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(DISTINCT chosen_at) FROM consultation_slots WHERE card_id=:id"),
                           dict(id=cid)) == 2


def test_a_evidence_must_match_card_class_and_child(seeded_db):
    from dataclasses import replace

    from app.modules.documents import ports
    from tests.integration.db.test_a_decisions import prepare
    from tests.integration.db.test_a_sources import EVENT, PARENT, upload

    _, (cid,), _ = prepare(seeded_db)
    upload(f"{EVENT} 수건")
    with seeded_db.begin() as conn:
        notice, = ports.calendar(conn, seed.ORG, PARENT, "inquiry", EVENT)
        evidence = [dict(chunk_id=notice["id"], quote="수건", score=1.0)]
        other = conn.scalar(seed_text(conn, """
            WITH req AS (
                INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
                VALUES (:org,:room,:child,:parent,gen_random_uuid(),'inquiry',:_pii_body) RETURNING id
            )
            INSERT INTO cards(org_id,request_id,kind,status)
            SELECT :org,id,'reply_draft','pending' FROM req RETURNING id
        """, writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': '[TEST] 다른 반'}), dict(org=seed.ORG, room=seed.CLASS_SUN, child=seed.CHILD_OTHER, parent=seed.PARENT_OTHER))
        with pytest.raises(PermissionError):
            ports.replace_evidence(conn, seed.ORG, PARENT, "inquiry", other, evidence)
        assert not conn.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:id"), dict(id=other))
        with pytest.raises(PermissionError):
            ports.replace_evidence(conn, seed.ORG, replace(PARENT, child_id=seed.demo_id("503")), "inquiry", cid, evidence)
        assert conn.scalar(text("SELECT version FROM cards WHERE id=:cid"), dict(cid=cid)) == 1
        ports.replace_evidence(conn, seed.ORG, PARENT, "inquiry", cid, evidence)
        assert conn.scalar(seed_text(conn, "SELECT quote FROM card_evidence WHERE card_id=:cid", reads=('card_evidence.quote',)), dict(cid=cid)) == "수건"


def prepare_consultation(client, engine):
    from tests.integration.db.test_a_decisions import prepare

    rid, (cid,), _ = prepare(engine, "consultation")
    url = f"{BASE}/requests/{rid}"
    slot = client.get(url, headers=auth(seed.PARENT)).json()["consultation"]["slots"][0]
    return url, cid, slot["id"]


def test_a_extra_message_blocks_previous_slots(db_client, seeded_db):
    url, _, slot = prepare_consultation(db_client, seeded_db)
    parent = auth(seed.PARENT)
    assert db_client.post(url + "/messages", headers=parent, json=dict(body="[TEST] 다른 날 가능할까요?")).status_code == 201
    assert db_client.get(url, headers=parent).json()["consultation"]["slots"] == []
    choice = db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[slot]))
    assert choice.status_code == 409, choice.text
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT chosen_at FROM consultation_slots WHERE id=:id"), dict(id=slot))


@pytest.mark.parametrize("automatic", [False, True])
def test_a_held_reassignment_allows_reselection_after_resume(db_client, seeded_db, automatic):
    from datetime import datetime, timedelta

    from app.core.schedule import KST
    from tests.integration.db.test_a_decisions import decide

    url, cid, slot = prepare_consultation(db_client, seeded_db)
    parent = auth(seed.PARENT)
    assert db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[slot])).status_code == 200
    until = datetime.now(KST).date() + timedelta(days=2)
    held = decide(db_client, cid, "hold", reason_text="[TEST] 확인", hold_until=str(until))
    assert held.status_code == 200, held.text
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            SELECT org_id,:teacher,period,'meeting' FROM consultation_slots WHERE id=:slot
        """), dict(teacher=seed.TEACHER_OTHER, slot=slot))
    reassign(db_client, cid)
    assert db_client.get(url, headers=parent).json()["request"]["status"] == "on_hold"
    if automatic:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=cid))
        resumed = db_client.get(url, headers=parent)
    else:
        resumed = decide(db_client, cid, "resume", version=3, actor=seed.TEACHER_OTHER)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["request"]["status"] == "needs_info"
    candidates = db_client.get(url, headers=parent).json()["consultation"]["slots"]
    assert slot not in [s["id"] for s in candidates]
    chosen = db_client.post(url + "/slot-choices", headers=parent, json=dict(slot_ids=[candidates[0]["id"]]))
    assert chosen.status_code == 200, chosen.text


def test_a_repeat_preference_preserves_proposal_and_event(db_client, seeded_db):
    url, cid, _ = prepare_consultation(db_client, seeded_db)

    def propose(preferred):
        result = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                                json=dict(none_fit=True, preferred_times=preferred))
        assert result.status_code == 200, result.text
        return result.json()["slots"]

    first = propose("[TEST] 오후")
    assert first and propose("[TEST] 오후") == first
    with seeded_db.connect() as conn:
        assert sum('preferred_times' in row["detail"] for row in fixture_event_rows(conn, "card_id=:id AND action='info_requested'", {"id": cid})) == 1
    assert propose("[TEST] 오전") != first
