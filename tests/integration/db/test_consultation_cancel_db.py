"""[TEST] 확정 상담 취소의 동시성·A 판 다시 잡기·원문 정리·마이그레이션을 실제 PG에서 확인해요."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from types import SimpleNamespace

from alembic import command
from sqlalchemy import text

from app.core.schedule import KST
from app.maintenance import purge_withdrawn
from app.mock import seed
from tests.integration.api.test_consultation_reminders import booking as occupy
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_cards import BASE, auth

REASON = "[TEST] 선생님 사정이 생겼어요"


def booked(client, engine, design):
    if design == "a":
        rid, (cid,), _ = prepare(engine, "consultation")
    else:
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
    rid, _, bid, _ = booked(db_client, seeded_db, "legacy")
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


def test_a_reschedule_reopens_links_and_confirms_again(db_client, seeded_db):
    rid, cid, bid, slot = booked(db_client, seeded_db, "a")
    assert cancel(db_client, seed.TEACHER, bid, reschedule=True).status_code == 200
    with seeded_db.connect() as c:
        assert c.execute(text("SELECT status,version FROM cards WHERE id=:id"), {"id": cid}).one() == ("pending", 3)
        assert c.scalar(text("SELECT string_agg(DISTINCT status,',') FROM agent_reviews WHERE card_id=:id"), {"id": cid}) == "pending"
        assert c.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), {"id": slot}) == "discarded"
        fresh = c.scalars(text("SELECT id FROM consultation_slots WHERE card_id=:id AND status='proposed' ORDER BY rank"),
                          {"id": cid}).all()
        kinds = c.scalars(text("SELECT kind FROM notifications WHERE request_id=:id AND created_at>=now()-interval '1 minute'"),
                          {"id": rid}).all()
    assert len(fresh) == 3 and kinds.count("consultation_cancelled") == 1 and "rejected" not in kinds
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json={"slot_ids": fresh[:1]}).status_code == 200
    again = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json={"version": 3, "slot_id": fresh[0]})
    assert again.status_code == 200, again.text
    assert again.json()["request"]["status"] == "sent_or_booked"
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), {"id": cid}) == 2


def test_purge_removes_cancel_reason_and_migration_roundtrips(db_client, seeded_db, alembic_config):
    rid, _, bid, _ = booked(db_client, seeded_db, "legacy")
    assert cancel(db_client, seed.TEACHER, bid).status_code == 200
    with seeded_db.begin() as c:
        assert c.scalar(told := text("SELECT count(*) FROM notifications WHERE strpos(body,:reason)>0"), {"reason": REASON}) == 1
        c.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:id"), {"id": seed.CHILD})
    assert purge_withdrawn.purge_due() >= 1
    with seeded_db.connect() as c:
        detail = c.scalar(text("SELECT detail FROM events WHERE action='cancelled' AND detail->>'booking_id'=:id"), {"id": bid})
        assert c.scalar(told, {"reason": REASON}) == 0  # 이유가 적힌 알림도 함께 지워요
    assert detail["cancelled_by"] == "teacher" and "reason_text" not in detail
    command.downgrade(alembic_config, "-1")
    command.upgrade(alembic_config, "head")


def test_video_request_reschedule_gets_candidates_even_when_the_only_room_is_full(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, "consultation", consult_mode="video")
    parent = auth(seed.PARENT)
    slot = db_client.get(f"{BASE}/requests/{rid}", headers=parent).json()["consultation"]["slots"][0]
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=parent, json={"slot_ids": [slot["id"]]}).status_code == 200
    result = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json={"version": 1, "slot_id": slot["id"]})
    assert result.status_code == 200, result.text
    start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    full, _ = occupy(SimpleNamespace(engine=seeded_db), start, teacher=seed.TEACHER_OTHER)
    with seeded_db.begin() as c:  # 상담실 하나를 다른 담임의 대면 예약이 앞으로 14일 내내 쓰고 있어요
        c.execute(text("UPDATE rooms SET is_active=false WHERE org_id=:org AND id<>(SELECT room_id FROM consultation_bookings WHERE id=:id)"),
                  {"org": seed.ORG, "id": full})
        c.execute(text("UPDATE consultation_bookings SET period=tstzrange(:s,:e,'[)') WHERE id=:id"),
                  {"s": start, "e": start + timedelta(days=15), "id": full})
    assert cancel(db_client, seed.TEACHER, result.json()["booking"]["id"], reschedule=True).status_code == 200
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND status='proposed'"), {"id": cid}) == 3
