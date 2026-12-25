"""[TEST] 일부만 답하고 나머지를 알려 드리기로 한 답은 보낸 뒤에도 선생님 차례에 남아요."""

import json

from sqlalchemy import text

from app.mock import seed
from app.modules.cards import commands as cards
from tests.integration.api.helpers import err
from tests.integration.db.test_a_decisions import ORG, decide, prepare
from tests.integration.db.test_reply_owner_turn import _turn


def test_sent_promise_stays_on_teacher_turn_until_wrapped(db_client, seeded_db):
    """AI가 일부만 답하고 '나머지는 확인한 뒤 알려 드릴게요'로 쓴 초안(partial)을 그대로 보내면 할 일이 남아요."""
    _, (promised,), _ = prepare(seeded_db)
    _, (answered,), _ = prepare(seeded_db)
    with seeded_db.begin() as conn:
        card = cards.get_card(conn, ORG, promised)
        conn.execute(text("UPDATE cards SET draft=CAST(:d AS jsonb) WHERE id=:id"), dict(id=promised, d=json.dumps(
            dict(card["draft"], text="[TEST] 점심은 카레예요. 간식은 선생님이 확인한 뒤 알려 드릴게요.", partial=True))))
    for cid in (promised, answered):
        assert decide(db_client, cid, "approve", 1).json()["request"]["status"] == "sent_or_booked"
    assert _turn(db_client, seed.TEACHER, promised) and not _turn(db_client, seed.TEACHER, answered)
    assert _turn(db_client, seed.TEACHER, answered, "done")
    err(decide(db_client, answered, "complete", 2, reason_text="[TEST] 전화로 알림"), 409, "INVALID_TRANSITION")
    wrapped = decide(db_client, promised, "complete", 2, reason_text="[TEST] 전화로 알려 드렸어요")
    assert wrapped.status_code == 200, wrapped.text
    assert wrapped.json()["request"]["status"] == "completed"
    assert _turn(db_client, seed.TEACHER, promised, "done")
