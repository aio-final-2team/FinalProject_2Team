"""[TEST] 원장 지시와 담임 교체가 모두 끝난 뒤 수동 상담 질문의 담당과 권한을 확인한다."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import anyio
import pytest
from sqlalchemy import event, text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_r2fix_a import design_a as design_a, follow_up
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.mark.parametrize("timing,replace,extra", [
    ("before_insert", True, True), ("before_insert", True, False), ("before_insert", False, True),
    ("before_instruction", True, True), ("before_instruction", False, True),
    ("waiting", True, True), ("waiting", False, True),
])
def test_manual_question_during_teacher_change(db_client, seeded_db, design_a, timing, replace, extra):
    rid, tasks = queued("[TEST] 아이가 다쳤어요. 상담 부탁해요.", "consultation")
    anyio.run(tasks)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET user_id=:other WHERE classroom_id=:room"),
                     dict(other=seed.TEACHER_OTHER, room=seed.CLASS_STAR))
    if extra:
        follow_up(db_client, rid)
    report, = [c for c in cards_of(seeded_db, rid) if c["status"] == "pending"]
    assert report["kind"] == "director_report"

    def instruct():
        return db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, instruction="[TEST] 추가 질문해 주세요."))

    def change_teacher(conn):
        conn.execute(text("SET LOCAL lock_timeout='3s'"))
        sql = "UPDATE classroom_staff SET user_id=:teacher" if replace else "DELETE FROM classroom_staff"
        assert conn.execute(text(sql + " WHERE classroom_id=:room AND user_id=:other"),
                            dict(room=seed.CLASS_STAR, other=seed.TEACHER_OTHER, teacher=seed.TEACHER)).rowcount == 1

    if timing == "before_insert":
        inserting, committed = Event(), Event()

        def pause(conn, cursor, statement, parameters, context, many):
            if "INSERT INTO agent_reviews" in statement:
                inserting.set()
                assert committed.wait(10)

        event.listen(seeded_db, "before_cursor_execute", pause)
        try:
            with ThreadPoolExecutor(1) as pool:
                result = pool.submit(instruct)
                try:
                    assert inserting.wait(10)
                    with seeded_db.begin() as conn:
                        change_teacher(conn)
                finally:
                    committed.set()
                response = result.result(10)
        finally:
            event.remove(seeded_db, "before_cursor_execute", pause)
    elif timing == "waiting":
        with ThreadPoolExecutor(1) as pool:
            with seeded_db.begin() as conn:
                change_teacher(conn)
                result = pool.submit(instruct)
                deadline = monotonic() + 10
                while not conn.scalar(text("""
                    SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted
                                   AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))
                """)):
                    assert monotonic() < deadline and not result.done()
                    sleep(0.01)
            response = result.result(10)
    else:
        with seeded_db.begin() as conn:
            change_teacher(conn)
        response = instruct()
    assert response.status_code == 200, response.text
    with seeded_db.connect() as conn:
        question = conn.execute(text("""
            SELECT c.id, c.status, r.status AS review_status, q.assignee_id AS owner,
                   c.assignee_id AS teacher, r.assignee_id AS reviewer
            FROM agent_reviews r JOIN cards c ON c.id=r.card_id JOIN requests q ON q.id=c.request_id
            WHERE q.id=:rid AND r.kind='needs_info' AND r.purpose='manual' AND c.kind='reply_draft'
        """), dict(rid=rid)).one()

    url = f"{BASE}/requests/{rid}"

    def attempt(actor, answer):
        detail = db_client.get(url, headers=auth(actor))
        card = db_client.get(f"{BASE}/cards/{question.id}", headers=auth(actor))
        decision = decide(db_client, question.id, "edit_approve", actor=actor, edited_content={"text": answer})
        return detail.status_code, card.status_code, decision.status_code

    assert attempt(seed.TEACHER_OTHER, "[TEST] 옛 담임 답") == (404, 404, 404)
    assert question.owner == question.teacher == question.reviewer == (seed.TEACHER if replace else None)
    assert question.status == question.review_status == ("pending" if replace else "unassigned")
    if replace:
        assert attempt(seed.TEACHER, "[TEST] 새 담임 답") == (200, 200, 200)
    else:
        assert response.json()["next_action"] == "reassign"
    messages = db_client.get(url, headers=auth(seed.PARENT)).json()["messages"]
    replies = [m["body"] for m in messages if m["sender_role"] != "parent"]
    assert replies == (["[TEST] 새 담임 답"] if replace else [])
