"""[TEST] 담임 교체 후 긴급 상담의 원장 지시와 보호자에게 도착한 답을 확인한다."""

import anyio
import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_r2fix_a import design_a as design_a, follow_up
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.mark.parametrize("extra_message", [True, False])
def test_manual_question_after_teacher_change(db_client, seeded_db, design_a, extra_message):
    rid, tasks = queued("[TEST] 아이가 다쳤어요. 상담 부탁해요.", "consultation")
    anyio.run(tasks)
    url = f"{BASE}/requests/{rid}"
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET user_id=:new WHERE user_id=:old"),
                     dict(old=seed.TEACHER, new=seed.TEACHER_OTHER))
    if extra_message:
        follow_up(db_client, rid)
    assert db_client.get(url, headers=auth(seed.TEACHER)).status_code == 404
    report, = [c for c in cards_of(seeded_db, rid) if c["status"] == "pending"]
    assert report["kind"] == "director_report"
    result = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                            json=dict(version=1, instruction="[TEST] 추가 질문해 주세요."))
    assert result.status_code == 200, result.text
    with seeded_db.connect() as conn:
        question = conn.execute(text("""
            SELECT c.id, c.assignee_id AS teacher, r.assignee_id AS reviewer
            FROM agent_reviews r JOIN cards c ON c.id=r.card_id
            WHERE c.request_id=:rid AND r.kind='needs_info' AND r.purpose='manual'
              AND c.kind='reply_draft' AND c.status='pending'
        """), dict(rid=rid)).one()

    def attempt(actor, answer):
        detail = db_client.get(url, headers=auth(actor))
        card = db_client.get(f"{BASE}/cards/{question.id}", headers=auth(actor))
        decision = decide(db_client, question.id, "edit_approve", actor=actor, edited_content={"text": answer})
        return detail.status_code, card.status_code, decision.status_code

    old = attempt(seed.TEACHER, "[TEST] 옛 담임 답")
    new = attempt(seed.TEACHER_OTHER, "[TEST] 새 담임 답")
    messages = db_client.get(url, headers=auth(seed.PARENT)).json()["messages"]
    replies = [m["body"] for m in messages if m["sender_role"] != "parent"]
    assert (old, new, replies) == ((404, 404, 404), (200, 200, 200), ["[TEST] 새 담임 답"])
    assert question.teacher == question.reviewer == seed.TEACHER_OTHER
