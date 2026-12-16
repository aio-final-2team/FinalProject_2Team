"""[TEST] 보호자 추가 글로 대체된 원장 보고와 상담 선택을 검증한다."""

import anyio
import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def parent_notices(engine, rid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT recipient_id,card_id FROM notifications WHERE request_id=:rid AND kind='parent_message'
        """), dict(rid=rid)).all()


@pytest.mark.parametrize("initial,latest,count", [
    pytest.param(QUESTION, QUESTION, 1, id="teacher_escalate"),
    pytest.param("[TEST] 원비 결제해 주세요?", "식단? 준비물?", 2, id="payment"),
])
def test_followup_after_report_allows_reply(db_client, seeded_db, design_a, evidence, initial, latest, count):
    upload("[TEST] 식단은 비빔밥, 준비물은 물통")
    rid, tasks = queued(initial)
    anyio.run(tasks)
    if initial == QUESTION:
        reply, = cards_of(seeded_db, rid)
        raised = decide(db_client, reply["id"], "escalate")
        assert raised.status_code == 200, raised.text
    previous = cards_of(seeded_db, rid)
    assert any(c["kind"] == "director_report" and c["status"] == "pending" for c in previous)
    posted = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": latest})
    assert posted.status_code == 201, posted.text
    cards = cards_of(seeded_db, rid)
    old = {c["id"] for c in previous}
    assert all(c["status"] == "rejected" for c in cards if c["id"] in old)
    replies = [c for c in cards if c["id"] not in old]
    assert [(c["kind"], c["status"]) for c in replies] == [("reply_draft", "pending")] * count
    notices = parent_notices(seeded_db, rid)
    assert all(c["check_result"]["passed"] for c in replies)
    for card in replies:
        approved = decide(db_client, card["id"])
        assert approved.status_code == 200, (approved.text, notices, old)
    assert approved.json()["request"]["status"] == "sent_or_booked"
    assert len(notices) == 1 and notices[0] in [(seed.TEACHER, c["id"]) for c in replies]
