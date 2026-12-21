"""[TEST] 상담 재제안의 담당과 실제 PostgreSQL 잠금 순서를 확인한다."""

from sqlalchemy import event, text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_a import prepare_consultation, reassign


def empty_reproposal(client, url):
    response = client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                           json=dict(none_fit=True, preferred_times="2099-01-01"))
    assert response.status_code == 200, response.text
    assert response.json()["slots"] == []


def test_question_follows_reassigned_teacher(db_client, seeded_db):
    url, cid, _ = prepare_consultation(db_client, seeded_db)
    reassign(db_client, cid)
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM classroom_staff WHERE user_id=:id"), dict(id=seed.TEACHER))
    old = auth(seed.TEACHER)
    assert db_client.get(url, headers=old).status_code == 404

    empty_reproposal(db_client, url)
    with seeded_db.connect() as conn:
        question = conn.execute(text("""
            SELECT c.id, c.assignee_id AS teacher, r.assignee_id AS reviewer
            FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE r.dispatch_id=(SELECT dispatch_id FROM agent_reviews WHERE card_id=:cid)
              AND r.kind='needs_info' AND c.kind='reply_draft' AND c.status='pending'
        """), dict(cid=cid)).one()
    detail = db_client.get(url, headers=old)
    card = db_client.get(f"{BASE}/cards/{question.id}", headers=old)
    denied = decide(db_client, question.id, actor=seed.TEACHER)
    approved = decide(db_client, question.id, actor=seed.TEACHER_OTHER)
    assert (detail.status_code, card.status_code, denied.status_code, approved.status_code) == (404, 404, 404, 200)
    assert question.teacher == question.reviewer == seed.TEACHER_OTHER
    assert len(db_client.get(url, headers=auth(seed.PARENT)).json()["messages"]) == 2


def test_empty_reproposal_lock_order(db_client, seeded_db):
    url, cid, _ = prepare_consultation(db_client, seeded_db)
    with seeded_db.connect() as conn:
        key = conn.scalar(text("SELECT dispatch_id FROM agent_reviews WHERE card_id=:id"), dict(id=cid))
    locks = []

    def record_lock(conn, cursor, statement, parameters, context, executemany):
        sql = " ".join(statement.lower().split())
        if " for update" in sql or " for no key update" in sql:
            table = sql.split(" from ")[1].split()[0]
            if table == "agent_dispatch":
                assert parameters["id"] == key
            locks.append(table)
        elif sql.startswith("update consultation_slots "):
            locks.append("discard")

    event.listen(seeded_db, "after_cursor_execute", record_lock)
    try:
        empty_reproposal(db_client, url)
    finally:
        event.remove(seeded_db, "after_cursor_execute", record_lock)
    # 같은 행을 다시 확인하는 SQL과 최초 잠금을 구분한다.
    assert list(dict.fromkeys(locks)) == ["requests", "agent_dispatch", "cards", "consultation_slots", "discard"], locks
    assert "agent_dispatch" not in locks[locks.index("consultation_slots"):]


def test_missing_dispatch_link_keeps_proposal(db_client, seeded_db):
    url, cid, slot = prepare_consultation(db_client, seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_reviews SET card_id=NULL WHERE card_id=:id"), dict(id=cid))
    result = db_client.post(url + "/slot-choices", headers=auth(seed.PARENT),
                            json=dict(none_fit=True, preferred_times="2099-01-01"))
    assert result.status_code == 409 and result.json()["error"]["code"] == "INVALID_TRANSITION"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), dict(id=slot)) == "proposed"
