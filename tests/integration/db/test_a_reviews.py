"""[TEST] 감독 카드와 논리 검토를 격리 DB에서 함께 검증한다."""

from db.seeds.pii import seed_text




from dataclasses import replace
from datetime import date
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.core.pii_fields import codec_row
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from agents.graphs.work_types import ROUTES
from app.core.errors import ApiError
from app.mock import seed
from app.modules.cards import commands as cards, ports
from app.modules.orchestration.interfaces import CardDraft, Scope
from db.seeds.consultations import seed_consultations
from db.seeds.demo import seed_demo

ORG = seed.ORG
REPLY = CardDraft("reply_draft", "reply", {"text": "[TEST] 010-1234-5678"})


def reader(table):
    def read(conn, org_id, key, *, lock=False):
        sql = f"SELECT * FROM {table} WHERE id=:id AND org_id=:org"
        row = conn.execute(text(sql + (" FOR NO KEY UPDATE" if lock else "")),
                           dict(id=key, org=org_id)).mappings().one_or_none()
        if not row:
            raise ApiError(404, "NOT_FOUND")
        return codec_row(row, table, decrypting=True)
    return read


@pytest.fixture(scope="module")
def database(db_engine):
    command.upgrade(Config("apps/api/alembic.ini"), "head")
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE organizations CASCADE"))
        seed_demo(connection, write_media=False)
    return db_engine


@pytest.fixture
def conn(database, monkeypatch):
    # 03·08의 조회 계약만 대역으로 둔다. 참조와 잠금은 실제 DB에 적용한다.
    monkeypatch.setattr(ports, "dispatch", reader("agent_dispatch"))
    monkeypatch.setattr(ports, "request", reader("requests"))
    with database.connect() as connection:  # 매번 바깥 트랜잭션을 롤백한다.
        yield connection


def assign(conn, work="inquiry", source="request", key=None, child=seed.CHILD):
    args = dict(org=ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER, incident=uuid4(), child=child,
                source=source, work=work, role=ROUTES[work], parent=seed.PARENT)
    if key is None:
        key = conn.scalar(seed_text(conn, """
            INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
            VALUES (:org,:room,:child,:parent,gen_random_uuid()::text,:work,:_pii_body) RETURNING id
        """, writes={'_pii_body': 'requests.body'}, defaults={'_pii_body': "[TEST]"}), args)
    return conn.scalar(text("""
        INSERT INTO agent_dispatch(org_id,incident_id,input_version,seq,work_type,role,source_kind,source_id,
                                   classroom_id,teacher_id,child_id,trace_id)
        VALUES (:org,:incident,1,0,:work,:role,:source,:key,:room,:teacher,:child,'[TEST]') RETURNING id
    """), dict(args, key=str(key)))


def test_replay_purpose_and_scope(conn):
    item = assign(conn)
    cid = cards.save_card(conn, ORG, item, REPLY)
    assert cards.save_card(conn, ORG, item, REPLY) == cid
    rid = cards.save_review(conn, ORG, item, REPLY, card_id=cid)
    assert cards.save_review(conn, ORG, item, REPLY) == rid
    assert cards.save_review(conn, ORG, item, replace(REPLY, purpose="other")) != rid
    assert len(cards.reviews(conn, ORG, item)) == 2
    assert conn.scalar(text("SELECT count(*) FROM cards WHERE kind='reply_draft'")) == 1
    scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, date.today(), child_id=seed.CHILD, guardian_id=seed.PARENT)
    assert [r["draft"]["text"] for r in cards.open_cards(conn, ORG, scope, "inquiry")] == ["[TEST] [전화번호]"] * 2
    assert not cards.open_cards(conn, ORG, replace(scope, guardian_id=seed.PARENT_OTHER), "inquiry")
    assert not cards.open_cards(conn, ORG, scope, "complaint")


def test_reject_replaces_only_reference(conn):
    item = assign(conn)
    old = cards.save_card(conn, ORG, item, REPLY)
    conn.execute(text("UPDATE cards SET status='rejected' WHERE id=:id"), {"id": old})
    new = cards.save_card(conn, ORG, item, replace(REPLY, payload={"text": "[TEST] 새 글"}))
    row, = cards.reviews(conn, ORG, item)
    assert (row["version"], row["card_id"], row["status"]) == (2, new, "pending")
    assert old != new and cards.get_card(conn, ORG, old)["status"] == "rejected"


def test_draft_and_ranked_evidence_rollback(conn):
    draft = replace(REPLY, payload=dict(REPLY.payload, check_result={"passed": False}, check_attempts=2))
    cid = cards.save_card(conn, ORG, assign(conn), draft)
    a, b = conn.scalars(text("SELECT id FROM document_chunks WHERE org_id=:org ORDER BY id LIMIT 2"), {"org": ORG})
    old = {"chunk_id": a, "score": 1.0, "quote": "[TEST]"}
    cards.replace_evidence(conn, ORG, cid, [old, old, {"source": "daily_note"}])
    before = cards.get_card(conn, ORG, cid)
    assert before["check_result"] == {"passed": False} and before["check_attempts"] == 2
    assert before["draft"]["note_evidence"] == [{"source": "daily_note"}]
    changes = {"draft": {"text": "[TEST] 새 글"}, "evidence": [{"chunk_id": b}, {"chunk_id": -1}]}
    with pytest.raises(IntegrityError) as exc:
        cards.update_card(conn, ORG, cid, 2, changes)
    assert exc.value.orig.sqlstate == "23503" and cards.get_card(conn, ORG, cid) == before
    query = seed_text(conn, "SELECT chunk_id,rank,quote FROM card_evidence WHERE card_id=:id ORDER BY rank", reads=('card_evidence.quote',))
    assert conn.execute(query, dict(id=cid)).all() == [(a, 1, "[TEST]")]
    changes["evidence"] = [{"chunk_id": b}, {"chunk_id": str(b)}, old]
    cards.update_card(conn, ORG, cid, 2, changes)
    assert conn.execute(query, dict(id=cid)).all() == [(b, 1, None), (a, 2, "[TEST]")]
    assert cards.get_card(conn, ORG, cid)["draft"] == changes["draft"]
    with pytest.raises(ApiError):
        cards.replace_evidence(conn, ORG, cid, [{"chunk_id": 1.5}])


@pytest.mark.parametrize("status", ["pending", "in_review", "done"])
def test_human_edit_or_sent_holds_review_only(conn, status):
    item = assign(conn)
    cid = cards.save_card(conn, ORG, item, REPLY)
    conn.execute(seed_text(conn, """UPDATE cards SET status=:status,version=2,draft=CAST(:_pii_draft AS jsonb)
                         WHERE id=:id""", writes={'_pii_draft': 'cards.draft'}, defaults={'_pii_draft': '{"text": "[TEST] 교사"}'}), dict(id=cid, status=status))
    before = cards.get_card(conn, ORG, cid)
    cards.update_card(conn, ORG, cid, 2, {"draft": {}})
    cards.replace_evidence(conn, ORG, cid, [])
    assert cards.get_card(conn, ORG, cid) == before
    row, = cards.reviews(conn, ORG, item)
    assert (row["status"], row["version"]) == ("on_hold", 2)


def test_stale_and_human_only(conn):
    cid = cards.save_card(conn, ORG, assign(conn), REPLY)
    cards.update_card(conn, ORG, cid, 1, {"draft": {"text": "[TEST]"}})
    with pytest.raises(ApiError, match="CARD_VERSION_CONFLICT") as exc:
        cards.update_card(conn, ORG, cid, 1, {"draft": {}})
    assert exc.value.status == 409 and exc.value.details["current_version"] == 2
    with pytest.raises(ApiError):
        cards.update_card(conn, ORG, cid, 2, {"draft": {}, "status": "done"})
    with pytest.raises(ApiError):
        cards.save_approval(conn, ORG, cid, 2, seed.TEACHER, {"decision": "approve"})
    assert not conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=cid))


def test_wrong_org_and_other_request(conn):
    item = assign(conn)
    other = assign(conn)
    cid = cards.save_card(conn, ORG, other, REPLY)
    mixed = assign(conn, "consultation", key=cards.get_card(conn, ORG, cid)["request_id"])
    with pytest.raises(ApiError):
        cards.save_review(conn, ORG, mixed, CardDraft("needs_info", "ask", {}), card_id=cid)
    with pytest.raises(ApiError):
        cards.save_card(conn, seed.NEIGHBORHOOD_ORG, item, REPLY)
    with pytest.raises(ApiError):
        cards.save_review(conn, ORG, item, replace(REPLY, purpose=" "))
    with pytest.raises(ApiError):
        cards.save_review(conn, ORG, item, REPLY, card_id=cid)
    foreign = conn.scalar(text("""
        INSERT INTO cards(org_id,kind,subject_id) VALUES (:org,'reply_draft',gen_random_uuid()) RETURNING id
    """), dict(org=seed.NEIGHBORHOOD_ORG))
    with pytest.raises(ApiError):
        cards.save_review(conn, ORG, item, REPLY, card_id=foreign)
    assert not cards.reviews(conn, ORG, item)


def test_director_pending_and_retry(conn):
    item = assign(conn)
    draft = CardDraft("director_report", "human", {"summary": "[TEST]", "transcript": "private"})
    conn.execute(text("UPDATE users SET is_active=false WHERE role='director'"))
    rid = cards.save_review(conn, ORG, item, draft)
    assert cards.reviews(conn, ORG, item)[0]["status"] == "unassigned"
    conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.DIRECTOR))
    assert cards.save_review(conn, ORG, item, draft) == rid
    cid = cards.reviews(conn, ORG, item)[0]["card_id"]
    assert cards.save_card(conn, ORG, item, draft) == cid
    row, = cards.reviews(conn, ORG, item)
    assert (row["id"], row["assignee_id"], row["payload"]) == (rid, seed.DIRECTOR, {"summary": "[TEST]"})
    assert conn.scalar(text("SELECT count(*) FROM notifications WHERE card_id=:id"), dict(id=cid)) == 1


def test_empty_consultation(conn):
    item = assign(conn, "consultation")
    draft = CardDraft("needs_info", "ask", {"text": "[TEST]"})
    cards.save_review(conn, ORG, item, draft)
    cid = cards.reviews(conn, ORG, item)[0]["card_id"]
    assert cards.get_card(conn, ORG, cid)["kind"] == "reply_draft"
    assert cards.reviews(conn, ORG, item)[0]["kind"] == "needs_info"


def test_batch_and_private_note(conn):
    args = dict(org=ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER, child=seed.CHILD)
    batch = conn.scalar(text("""
        INSERT INTO daily_note_inputs(org_id,classroom_id,author_id,note_date)
        VALUES (:org,:room,:teacher,current_date) RETURNING id
    """), args)
    note = conn.scalar(text("""
        INSERT INTO daily_notes(org_id,input_id,child_id,note_date) VALUES (:org,:batch,:child,current_date) RETURNING id
    """), dict(args, batch=batch))
    item = assign(conn, "daily_note", "daily_note_input", batch, None)
    draft = CardDraft("daily_note", "child", {"text": "private"}, seed.CHILD, note)
    cid = cards.save_card(conn, ORG, item, draft)
    assert cards.get_card(conn, ORG, cid)["subject_id"] == batch
    assert cards.reviews(conn, ORG, item)[0]["daily_note_id"] == note
    with pytest.raises(ApiError):
        cards.save_review(conn, ORG, item, replace(draft, child_id=seed.CHILD_OTHER))
    seed_consultations(conn)
    private = conn.scalar(seed_text(conn, "\n        INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path,status,content,ai_original)\n        SELECT org_id,id,teacher_id,'[TEST]','draft',CAST(:_pii_content AS jsonb),CAST(:_pii_ai_original AS jsonb) FROM consultation_bookings WHERE id=:id RETURNING id\n    ", writes={'_pii_content': 'consultation_notes.content', '_pii_ai_original': 'consultation_notes.ai_original'}, defaults={'_pii_content': '{}', '_pii_ai_original': '{}'}), dict(id=seed.demo_id("9b1")))
    item = assign(conn, "consult_summary", "consultation_note", private)
    cards.save_review(conn, ORG, item, CardDraft("consult_summary", "summary", {"text": "private"},
                                                consultation_note_id=private))
    row, = cards.reviews(conn, ORG, item)
    assert private and row["consultation_note_id"] == private and row["payload"] == {} and not row["card_id"]
