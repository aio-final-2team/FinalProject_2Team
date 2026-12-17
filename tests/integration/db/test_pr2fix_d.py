"""[TEST] 답변 근거와 돌봄 처리의 legacy·A 경계를 검증해요."""

from db.seeds.pii import seed_text


from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.field_crypto import encrypt
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import answer
from app.modules.documents.tools import RequestToolbox
from app.modules.requests import care_read
from tests.integration.db.test_cards import auth
from tests.integration.db.test_care_read import BASE, submit


def test_legacy_extra_message_keeps_extracted_relation(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")

    class Reader:
        def json(self, system, user):
            response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                                      json={"body": "[TEST] 조금 늦을게요."})
            assert response.status_code == 201
            return {"pickup_relation": "할머니"}

    assert care_read.read_care(rid, Reader())
    with seeded_db.connect() as conn:
        assert conn.scalar(seed_text(conn, 'SELECT care_detail FROM requests WHERE id=:id', reads=('requests.care_detail',)), {"id": rid}).get("pickup_relation") == "할머니"


def inquiry(**fields):
    return dict({"org_id": seed.ORG, "classroom_id": seed.CLASS_STAR, "requester_id": seed.PARENT,
                 "child_id": seed.CHILD, "type": "inquiry", "created_at": datetime.now(KST)}, **fields)


def test_legacy_care_includes_other_guardian_of_same_child(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")
    req = inquiry(requester_id=seed.PARENT_OTHER)
    day = req["created_at"].date()
    assert not answer.care_request_chunks(req, day)
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:parent,'other')
        """), dict(org=seed.ORG, child=seed.CHILD, parent=seed.PARENT_OTHER))
    assert rid in {r["request_id"] for r in answer.care_request_chunks(req, day)}


def add_record(conn, day):
    return conn.scalar(seed_text(conn, """
        INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body)
        VALUES (:org,:room,:child,:day,:teacher,:_pii_body) RETURNING id
    """, writes={'_pii_body': 'daily_records.body'}, defaults={'_pii_body': '[TEST] 블록 놀이'}), dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, teacher=seed.TEACHER))


def test_legacy_child_records_allow_day_after_question(seeded_db):
    now = datetime.now(KST)
    with seeded_db.begin() as conn:
        record = add_record(conn, now.date())
    toolbox = RequestToolbox(inquiry(created_at=now - timedelta(days=1)))
    rows = toolbox.call("child_records", {"date": str(now.date())})
    assert [r["record_id"] for r in rows] == [str(record)]
    with pytest.raises(ValueError):
        toolbox.call("child_records", {"date": str(now.date() + timedelta(days=1))})


def add_note(conn, day):
    args = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, day=day, teacher=seed.TEACHER)
    batch = conn.scalar(text("""
        INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id)
        VALUES (:org,:room,:day,:teacher) RETURNING id
    """), args)
    return conn.scalar(seed_text(conn, """
        INSERT INTO daily_notes(org_id,input_id,child_id,note_date,content,status,confirmed_by,confirmed_at,sent_at)
        VALUES (:org,:batch,:child,:day,CAST(:_pii_content AS jsonb),'sent',:teacher,now(),now())
        RETURNING id
    """, writes={'_pii_content': 'daily_notes.content'}, defaults={'_pii_content': '{"items": [{"value": "가온과 놀았어요"}]}'}), dict(args, batch=batch))


def test_legacy_transfer_keeps_previous_class_evidence(seeded_db):
    day = datetime.now(KST).date() - timedelta(days=1)
    with seeded_db.begin() as conn:
        note = add_note(conn, day)
        record = add_record(conn, day)
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    req = inquiry(classroom_id=seed.CLASS_SUN)
    assert [r["note_id"] for r in answer.sent_note_chunks(req, day, day)] == [str(note)]
    assert [r["record_id"] for r in answer.record_chunks(req, [day])] == [str(record)]
    stranger = dict(req, requester_id=seed.PARENT_OTHER)
    assert not answer.sent_note_chunks(stranger, day, day)
    assert not answer.record_chunks(stranger, [day])


def test_legacy_sent_note_masks_other_child(seeded_db):
    day = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        conn.execute(text('UPDATE children SET display_name=:_pii_name WHERE id=:child'), {**({"child": seed.CHILD_OTHER}), '_pii_name': encrypt('가온', field='children.display_name')})
        add_note(conn, day)
    row, = answer.sent_note_chunks(inquiry(), day, day)
    assert row["quote"] == row["content"] == "○○과 놀았어요"


def test_transfer_uses_request_design_after_switch(seeded_db, monkeypatch):
    from dataclasses import replace
    from uuid import uuid4

    from app.core import config, users
    from app.modules.requests import commands
    from tests.integration.db.test_a_reply import start

    day = datetime.now(KST).date()
    with seeded_db.begin() as conn:
        rid = start(conn)
        old, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", body="[TEST] 오늘 어땠어요?",
                                 child_id=seed.CHILD, client_request_id=str(uuid4()), trace_id="[TEST]", design="legacy")
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:id"),
                     dict(room=seed.CLASS_SUN, id=seed.CHILD))
        add_note(conn, day)
        add_record(conn, day)
    req = inquiry(id=rid)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert not answer.sent_note_chunks(req, day, day)
    assert not answer.record_chunks(req, [day])
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    assert answer.sent_note_chunks(old, day, day)
    assert answer.record_chunks(old, [day])


def test_a_documents_recheck_current_class_assignment(seeded_db):
    from app.core.errors import ApiError
    from app.modules.documents import ports
    from tests.integration.db.test_a_sources import EVENT, ORG, STAFF, TODAY, upload

    upload(f"{EVENT} 반 전용 안내", visibility="staff")
    with seeded_db.begin() as conn:
        args = conn, ORG, STAFF, "event_check"
        assert len(ports.calendar(*args, EVENT)) == 1
        conn.execute(text("""
            UPDATE classroom_staff SET valid_to=:yesterday
            WHERE org_id=:org AND classroom_id=:room AND user_id=:actor
        """), dict(org=ORG, room=STAFF.classroom_id, actor=STAFF.actor_id, yesterday=TODAY - timedelta(days=1)))
        with pytest.raises(ApiError) as denied:
            ports.calendar(*args, EVENT)
        assert denied.value.status == 404
        with pytest.raises(ApiError):
            ports.documents(*args, "notice", EVENT)


@pytest.mark.parametrize("reread", [True, False])
def test_a_document_contacts_masked_for_both_models(seeded_db, monkeypatch, reread):
    import json

    from app.modules.documents import reply_service as reply
    from app.modules.orchestration.interfaces import Incident, WorkItem
    from tests.integration.db.test_a_reply import QUOTE, start
    from tests.integration.db.test_a_sources import EVENT, ORG, PARENT, upload

    email = "child@example.invalid"
    upload(f"{EVENT} {QUOTE} {email}")
    with seeded_db.begin() as conn:
        rid = start(conn)
        version = conn.scalar(text("SELECT id FROM request_messages WHERE request_id=:id"), {"id": rid})
        source, = reply.documents(conn, ORG, PARENT, "inquiry", "notice", EVENT)
    event = Incident(ORG, rid, "request", rid, version, "inquiry", PARENT, "[TEST]")
    calls = {}

    def respond(self, system, user):
        calls[self.role] = json.loads(user)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)],
                    no_evidence=False, conflict=False)

    monkeypatch.setattr(reply._Model, "json", respond)
    sources = [dict(source, content="[이메일]")] if reread else []
    result = reply.draft_answer(event, WorkItem(1, "inquiry"), sources)
    assert set(calls) == {"DOCUMENT", "CHECKER"}
    assert email not in str(calls)
    for data in calls.values():
        assert "[이메일]" in str(data["chunks"])
    assert result.cards[0].payload["evidence"][0]["quote"] == QUOTE


def test_a_cancel_between_review_and_save_skips_pending(db_client, seeded_db, monkeypatch):
    from dataclasses import replace

    from agents.graphs import dispatch
    from app.core import config
    from tests.integration.db.test_care_read import run_note

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    rid = submit(db_client, "pickup", "[TEST] 할머니가 데리러 가요.")
    save = dispatch._save

    def cancel_first(ports, event, claim, result, inputs):
        assert result.needs_info
        response = db_client.post(f"{BASE}/requests/{rid}/cancel", headers=auth(seed.PARENT))
        assert response.status_code == 200
        return save(ports, event, claim, result, inputs)

    monkeypatch.setattr(dispatch, "_save", cancel_first)
    run_note(rid)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "rejected"
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:id"), {"id": rid})
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:id AND status='open'"),
                               {"id": rid})


def test_recent_a_care_does_not_starve_legacy_sweep(seeded_db, monkeypatch):
    from uuid import uuid4

    from app.core import users
    from app.modules.requests import commands

    parent = users.get_user(seed.PARENT)

    def pickup(conn, design):
        row, _ = commands.intake(conn, parent, type="pickup", body="[TEST] 귀가 신청", child_id=seed.CHILD,
                                 client_request_id=str(uuid4()), trace_id="[TEST]", design=design)
        return row["id"]

    with seeded_db.begin() as conn:
        rid = pickup(conn, "legacy")
    with seeded_db.begin() as conn:
        for _ in range(50):
            pickup(conn, "a")
    calls = []
    monkeypatch.setattr(care_read, "read_care", lambda key: calls.append(key) or True)
    assert care_read.sweep_unread_care(limit=1) == 1
    assert calls == [rid]
