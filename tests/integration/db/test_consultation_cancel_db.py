"""[TEST] 확정 상담 취소의 동시성·A 판 다시 잡기·원문 정리·마이그레이션을 실제 PG에서 확인해요."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from alembic import command
from sqlalchemy import text

from app.core.schedule import KST
from app.maintenance import purge_withdrawn
from app.mock import seed
from tests.integration.db.test_cards import BASE, auth

REASON = "[TEST] 선생님 사정이 생겼어요"


def booked(client, engine):
    from tests.integration.db.test_cards import create
    rid, cid = create(client, "consultation")
    with engine.connect() as c:
        slot = c.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id"), {"id": cid})
    assert client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json={"slot_ids": [slot]}).status_code == 200
    result = client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json={"version": 1, "slot_id": slot})
    assert result.status_code == 200, result.text
    return rid, cid, result.json()["booking"]["id"], slot


def cancel(client, user, bid, **extra):
    return client.post(f"{BASE}/consultations/{bid}/cancel", headers=auth(user), json={"reason": REASON, **extra})


def test_two_simultaneous_cancels_and_a_delay_leave_one_cancelled_booking(db_client, seeded_db):
    rid, _, bid, _ = booked(db_client, seeded_db)
    with ThreadPoolExecutor(3) as pool:
        first, second = pool.submit(cancel, db_client, seed.TEACHER, bid), pool.submit(cancel, db_client, seed.PARENT, bid)
        late = pool.submit(db_client.post, f"{BASE}/consultations/{bid}/delay", headers=auth(seed.TEACHER),
                           json={"expected_end_at": (datetime.now(KST) + timedelta(hours=1)).isoformat()})
    assert sorted((first.result().status_code, second.result().status_code)) == [200, 409]
    assert late.result().status_code in (409, 422)
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT status FROM consultation_bookings WHERE id=:id"), {"id": bid}) == "cancelled"
        assert c.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='cancelled'"), {"id": rid}) == 1
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE request_id=:id AND kind='consultation_cancelled'"),
                        {"id": rid}) == 1


def test_purge_removes_cancel_reason_and_migration_roundtrips(db_client, seeded_db, alembic_config):
    rid, _, bid, _ = booked(db_client, seeded_db)
    assert cancel(db_client, seed.TEACHER, bid).status_code == 200
    with seeded_db.begin() as c:
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:id"), {"id": seed.CHILD})
    assert purge_withdrawn.purge_due() >= 1
    with seeded_db.connect() as c:
        detail = c.scalar(text("SELECT detail FROM events WHERE action='cancelled' AND detail->>'booking_id'=:id"), {"id": bid})
    assert detail["cancelled_by"] == "teacher" and "reason_text" not in detail
    command.downgrade(alembic_config, "-1")
    command.upgrade(alembic_config, "head")
