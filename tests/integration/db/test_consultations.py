"""실제 PG의 빈 시간 계산·배제 제약·동시 확정·알림 원자성을 검증해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, time, timedelta
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
import sys

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from app.core import schedule
from app.core.consultation_video import new_room
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import commands, ports, slots
from app.modules.consultations import audit as consultation_audit
from app.modules.orchestration.interfaces import CardDraft, Scope
from tests.integration.db.test_cards import BASE, auth, create


@pytest.fixture(autouse=True)
def isolated_timetable(seeded_db):
    # 이 파일은 개별 시험이 직접 만든 시간표를 검증해요. 데모 시드는 별도 시험에서 확인해요.
    with seeded_db.begin() as connection:
        connection.execute(text("DELETE FROM staff_busy_blocks"))


def future_day():
    day = datetime.now(KST).date() + timedelta(days=1)
    while not schedule.working_day(day):
        day += timedelta(days=1)
    return day


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), KST)


def find(connection, day, **extra):
    return slots.find_consult_slots(connection, seed.TEACHER, day, org_id=seed.ORG, **extra)


def add_booking(connection, teacher, room, start, end, status="confirmed", mode="in_person"):
    rid = connection.scalar(text("""
        INSERT INTO requests (org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
        VALUES (:org,:class,:child,:parent,:key,'consultation','[TEST] 충돌 일정') RETURNING id
    """), {"org": seed.ORG, "class": seed.CLASS_STAR, "child": seed.CHILD,
           "parent": seed.PARENT, "key": str(uuid4())})
    booking_id = connection.scalar(text("""
        INSERT INTO consultation_bookings (org_id,request_id,teacher_id,room_id,period,confirmed_by,status,mode,video_room)
        VALUES (:org,:request,:teacher,:room,tstzrange(:start,:end,'[)'),:user,:status,:mode,:video) RETURNING id
    """), {"org": seed.ORG, "request": rid, "teacher": teacher, "room": room,
           "start": start, "end": end, "user": seed.TEACHER, "status": status, "mode": mode,
           "video": new_room() if mode == "video" else None})
    return booking_id


def test_summary_uses_classroom_from_consultation_request_after_child_moves(seeded_db):
    day = future_day()
    with seeded_db.begin() as connection:
        room = connection.scalar(text("SELECT id FROM rooms WHERE org_id=:org ORDER BY id LIMIT 1"), {"org": seed.ORG})
        booking_id = add_booking(connection, seed.TEACHER, room, at(day, 9), at(day, 9, 30))
        booking = connection.execute(text("""
            SELECT b.id,b.request_id,r.child_id,r.classroom_id FROM consultation_bookings b
            JOIN requests r ON (r.id,r.org_id)=(b.request_id,b.org_id)
            WHERE b.org_id=:org AND b.id=:id
        """), {"org": seed.ORG, "id": booking_id}).mappings().one()
        original = connection.execute(text("SELECT name,age_group FROM classrooms WHERE id=:id"),
                                      {"id": booking["classroom_id"]}).mappings().one()
        connection.execute(text("UPDATE children SET classroom_id=:room WHERE org_id=:org AND id=:child"),
                           {"room": seed.CLASS_SUN, "org": seed.ORG, "child": booking["child_id"]})
        target = consultation_audit.legacy_context(connection, {"org_id": seed.ORG, "booking_id": booking["id"]})
        assert "request_classroom_id" not in target
        assert target["who"]["classroom"] == original["name"]
        assert target["who"]["age_group"] == original["age_group"]
        # 녹음을 올린 날이 아니라 예약된 상담 날이에요.
        assert target["who"]["event_day"] == day


def test_candidates_respect_work_hours_busy_blocks_half_open_bounds_and_limit(seeded_db, monkeypatch):
    day = future_day()
    monkeypatch.setattr(slots, "settings", replace(slots.settings, work_hours=(time(10, 15), time(12, 15))))
    with seeded_db.begin() as connection:
        connection.execute(text("""
            INSERT INTO staff_busy_blocks (org_id,user_id,period,kind)
            VALUES (:org,:user,tstzrange(:start,:end,'[)'),'meeting')
        """), {"org": seed.ORG, "user": seed.TEACHER, "start": at(day, 10, 45), "end": at(day, 11, 15)})
        result = find(connection, day)
        assert [s["start"] for s in result] == [at(day, 10, 15), at(day, 11, 15), at(day, 11, 45)]
        assert all(s["end"]-s["start"] == timedelta(minutes=30) for s in result)
        # 다른 교사 일정은 내 후보를 막지 않아요.
        connection.execute(text("""
            INSERT INTO staff_busy_blocks (org_id,user_id,period,kind)
            VALUES (:org,:user,tstzrange(:start,:end,'[)'),'class')
        """), {"org": seed.ORG, "user": seed.TEACHER_OTHER, "start": at(day, 9), "end": at(day, 18)})
        assert find(connection, day) == result


def test_weekend_holiday_closed_day_and_inactive_resources_have_no_candidates(seeded_db, monkeypatch):
    day = future_day()
    with seeded_db.begin() as connection:
        saturday = day + timedelta(days=(5-day.weekday()) % 7)
        assert find(connection, saturday) == []
        monkeypatch.setattr(schedule, "settings", replace(schedule.settings, holidays=(day,)))
        assert find(connection, day) == []
        monkeypatch.setattr(schedule, "settings", replace(schedule.settings, holidays=()))
        connection.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": seed.TEACHER})
        assert find(connection, day) == []
        connection.execute(text("UPDATE users SET is_active=true WHERE id=:id"), {"id": seed.TEACHER})
        connection.execute(text("UPDATE rooms SET is_active=false WHERE org_id=:org"), {"org": seed.ORG})
        assert find(connection, day) == []


def test_room_and_teacher_bookings_filter_candidates_but_cancelled_does_not(seeded_db):
    day = future_day()
    with seeded_db.begin() as connection:
        room = connection.scalar(text("SELECT id FROM rooms WHERE org_id=:org ORDER BY id LIMIT 1"), {"org": seed.ORG})
        another = uuid4()
        connection.execute(text("INSERT INTO rooms (id,org_id,name) VALUES (:id,:org,'[TEST] 상담실 2')"),
                           {"id": another, "org": seed.ORG})
        add_booking(connection, seed.TEACHER_OTHER, room, at(day, 9), at(day, 9, 30))
        result = find(connection, day)
        assert result[0]["start"] == at(day, 9) and result[0]["room_id"] == another
        # 다른 방이어도 같은 담임은 같은 시간에 상담할 수 없어요.
        add_booking(connection, seed.TEACHER, room, at(day, 9, 30), at(day, 10))
        add_booking(connection, seed.TEACHER, room, at(day, 10), at(day, 10, 30), "cancelled")
        result = find(connection, day)
        assert [s["start"] for s in result] == [at(day, 9), at(day, 10), at(day, 10, 30)]
        assert len({s["start"] for s in result}) == 3


def test_video_bookings_share_one_room_but_not_one_teacher(seeded_db):
    day = future_day()
    start, end = at(day, 9), at(day, 9, 30)
    with seeded_db.begin() as connection:
        room = connection.scalar(text("SELECT id FROM rooms WHERE org_id=:org LIMIT 1"), {"org": seed.ORG})
        # 한 상담실·한 시간에 화상 둘과 대면 하나까지 들어가요.
        for teacher, mode in ((seed.TEACHER, "video"), (seed.TEACHER_OTHER, "video"), (seed.DIRECTOR, "in_person")):
            add_booking(connection, teacher, room, start, end, mode=mode)
        for teacher, mode, name in ((seed.PARENT, "in_person", "room_id"), (seed.TEACHER, "video", "teacher_id")):
            with pytest.raises(IntegrityError) as error, connection.begin_nested():
                add_booking(connection, teacher, room, start, end, mode=mode)
            assert error.value.orig.diag.constraint_name == f"consultation_bookings_{name}_period_excl"


def test_live_parent_hold_blocks_new_candidates_and_expires_without_booking(db_client, seeded_db):
    rid, _ = create(db_client, "consultation")
    with seeded_db.begin() as connection:
        slot = connection.execute(text("""
            SELECT s.* FROM consultation_slots s JOIN cards c ON c.id=s.card_id
            WHERE c.request_id=:id ORDER BY s.rank LIMIT 1
        """), {"id": rid}).mappings().one()
        day, start = slot["period"].lower.date(), slot["period"].lower
        assert find(connection, day)[0]["start"] == start
        connection.execute(text("UPDATE consultation_slots SET status='chosen_by_parent',chosen_at=now() WHERE id=:id"),
                           {"id": slot["id"]})
        assert all(s["start"] != start for s in find(connection, day))
        connection.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '24 hours' WHERE id=:id"),
                           {"id": slot["id"]})
        assert find(connection, day)[0]["start"] == start
        assert connection.scalar(text("SELECT count(*) FROM consultation_bookings")) == 0


def test_only_active_consultation_rules_affect_proposals(db_client, seeded_db):
    with seeded_db.begin() as connection:
        connection.execute(text("""
            INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
            VALUES (:org,:owner,'tone','[TEST] 상담에 쓰지 않을 규칙','{"after":"16:00"}','active')
        """), {"org": seed.ORG, "owner": seed.TEACHER})
        rule_id = connection.scalar(text("""
            INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json)
            VALUES (:org,:owner,'slot_unavailable','[TEST] 오후부터','{"after":"14:00"}') RETURNING id
        """), {"org": seed.ORG, "owner": seed.TEACHER})
    rid, _ = create(db_client, "consultation")
    with seeded_db.begin() as connection:
        start = connection.scalar(text("""
            SELECT min(lower(s.period)) FROM consultation_slots s JOIN cards c ON c.id=s.card_id WHERE c.request_id=:id
        """), {"id": rid})
        assert start.hour == 9
        connection.execute(text("UPDATE memory_rules SET status='active' WHERE id=:id"), {"id": rule_id})
    rid, _ = create(db_client, "consultation")
    with seeded_db.connect() as connection:
        starts = connection.scalars(text("""
            SELECT lower(s.period) FROM consultation_slots s JOIN cards c ON c.id=s.card_id WHERE c.request_id=:id
        """), {"id": rid}).all()
        assert len(starts) == 3 and all(s.hour >= 14 for s in starts)


@pytest.mark.parametrize("status", ["on_hold", "escalated"])
def test_expired_choice_does_not_lock_request_when_not_awaiting_review(db_client, seeded_db, status):
    rid, cid, slot = prepare_chosen(db_client)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET status=:status WHERE id=:id"), {"id": rid, "status": status})
        connection.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '25 hours' WHERE id=:id"),
                           {"id": slot["id"]})
    with ThreadPoolExecutor(max_workers=1) as pool:
        with seeded_db.begin() as connection:
            connection.execute(text("SELECT id FROM requests WHERE id=:id FOR NO KEY UPDATE"), {"id": rid})
            response = pool.submit(db_client.get, BASE + "/cards?size=100", headers=auth(seed.TEACHER))
            try:
                assert response.result(timeout=1).status_code == 200
            finally:
                connection.rollback()
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"),
                                 {"id": slot["id"]}) == "chosen_by_parent"


def test_no_available_slots_stays_empty_and_none_fit_does_not_crash(db_client, seeded_db):
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE rooms SET is_active=false WHERE org_id=:org"), {"org": seed.ORG})
    rid, _ = create(db_client, "consultation")
    response = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                              json={"none_fit": True, "preferred_times": "[TEST] 다른 날"})
    assert response.status_code == 200 and response.json()["slots"] == []
    assert response.json()["request"]["status"] == "needs_info"


def prepare_chosen(client):
    rid, cid = create(client, "consultation")
    result = client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    slot = result["consultation"]["slots"][0]
    response = client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                           json={"slot_ids": [slot["id"]]})
    assert response.status_code == 200, response.text
    return rid, cid, slot


@pytest.mark.parametrize("collision", ["room", "teacher"] * 15)
def test_distinct_requests_simultaneously_confirming_conflict_only_store_one(db_client, seeded_db, collision):
    # 두 요청 모두 같은 후보를 받은 뒤 체크하도록 먼저 만들어요.
    first_rid, first_cid = create(db_client, "consultation")
    second_rid, second_cid = create(db_client, "consultation")
    pairs = []
    for index, (rid, cid) in enumerate(((first_rid, first_cid), (second_rid, second_cid))):
        slot = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["consultation"]["slots"][index]
        assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                              json={"slot_ids": [slot["id"]]}).status_code == 200
        pairs.append((rid, cid, slot))
    with seeded_db.begin() as connection:
        # 이전에 생긴 중복 체크가 확정 경합으로 들어온 상황이에요.
        connection.execute(text("UPDATE consultation_slots SET period=tstzrange(:start,:end,'[)') WHERE id=:id"),
                           {"id": pairs[1][2]["id"], **pairs[0][2]["period"]})
        if collision == "teacher":
            another = connection.scalar(text("INSERT INTO rooms (org_id,name) VALUES (:org,'[TEST] 방 2') RETURNING id"),
                                        {"org": seed.ORG})
            connection.execute(text("UPDATE consultation_slots SET room_id=:room WHERE id=:id"),
                               {"room": another, "id": pairs[1][2]["id"]})
        else:
            connection.execute(text("UPDATE consultation_slots SET teacher_id=:teacher WHERE id=:id"),
                               {"teacher": seed.TEACHER_OTHER, "id": pairs[1][2]["id"]})
    barrier = Barrier(2)

    def meet(connection, cursor, statement, parameters, context, executemany):
        if "pg_advisory_xact_lock" in statement and str(parameters.get("key", "")).startswith("consult:staff:"):
            barrier.wait(timeout=10)

    headers = auth(seed.TEACHER)

    def confirm(pair):
        _, cid, slot = pair
        return db_client.post(f"{BASE}/cards/{cid}/bookings", headers=headers,
                              json={"version": 1, "slot_id": slot["id"]})

    event.listen(seeded_db, "before_cursor_execute", meet)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(confirm, pairs))
    finally:
        event.remove(seeded_db, "before_cursor_execute", meet)
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    loser = next(pair for pair, response in zip(pairs, responses) if response.status_code == 409)
    failure = next(r for r in responses if r.status_code == 409)
    assert failure.json()["error"]["code"] == "SLOT_TAKEN"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM consultation_bookings")) == 1
        assert connection.scalar(text("SELECT count(*) FROM approvals")) == 1
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='booked'")) == 1
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": loser[0]}) == "needs_info"
        assert connection.execute(text("SELECT status,version FROM cards WHERE id=:id"), {"id": loser[1]}).one() == ("pending", 2)
        assert connection.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), {"id": loser[2]["id"]}) == "discarded"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='slot_conflict_reproposed'"),
                                 {"id": loser[0]}) == 1
        assert connection.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND round=2"),
                                 {"id": loser[1]}) == 3
        notifications = connection.execute(text("""
            SELECT recipient_id,kind,status,dedupe_key,deliver_after,created_at FROM notifications WHERE kind='consultation_booked'
        """)).mappings().all()
        assert len(notifications) == 1
        notice = notifications[0]
        assert notice["recipient_id"] == seed.PARENT and notice["status"] == "pending"
        assert notice["dedupe_key"] and notice["deliver_after"] == notice["created_at"]


@pytest.mark.parametrize("conflict", [False, True])
def test_notification_failure_rolls_back_booking_or_reproposal_and_slot_state(db_client, seeded_db, monkeypatch, conflict):
    from app.modules.requests import events

    rid, cid, slot = prepare_chosen(db_client)
    if conflict:
        with seeded_db.begin() as connection:
            chosen = connection.execute(text("SELECT * FROM consultation_slots WHERE id=:id"),
                                        {"id": slot["id"]}).mappings().one()
            add_booking(connection, chosen["teacher_id"], chosen["room_id"],
                        chosen["period"].lower, chosen["period"].upper)

    def failed(*args):
        raise RuntimeError("[TEST] 상담 알림 저장 실패")

    monkeypatch.setattr(events, "notify_event", failed)
    response = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER),
                              json={"version": 1, "slot_id": slot["id"]})
    assert response.status_code == 500 and response.json()["error"]["code"] == "INTERNAL_ERROR"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM consultation_bookings")) == int(conflict)
        assert connection.scalar(text("SELECT count(*) FROM approvals")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action IN ('approved','booked')")) == 0
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "awaiting_review"
        assert connection.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), {"id": slot["id"]}) == "chosen_by_parent"
        assert connection.execute(text("SELECT status,version FROM cards WHERE id=:id"), {"id": cid}).one() == ("pending", 1)
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='slot_conflict_reproposed'")) == 0
        assert connection.scalar(text("SELECT max(round) FROM consultation_slots WHERE card_id=:id"), {"id": cid}) == 1


@pytest.mark.parametrize("rule", [None, "after", [], 42, {"after": "25:00"}, {"after": "14:7"},
                                  {"after": "14:00:00"}, {"after": {}}, {"before": "wrong"}])
def test_malformed_rules_are_ignored(seeded_db, rule):
    with seeded_db.connect() as connection:
        assert find(connection, future_day(), rules=[rule]) == find(connection, future_day())


def test_after_rounds_up_on_working_grid_and_before_does_not_extend_day(seeded_db, monkeypatch):
    day = future_day()
    with seeded_db.connect() as connection:
        result = find(connection, day, rules=[{"after": "14:10", "before": "16:00"}])
        assert [s["start"] for s in result] == [at(day, 14, 30), at(day, 15), at(day, 15, 30)]
        assert find(connection, day, rules=[{"after": "14:10", "before": "14:45"}]) == []
        monkeypatch.setattr(slots, "settings", replace(slots.settings, work_hours=(time(10, 15), time(17, 15))))
        assert find(connection, day, rules=[{"after": "14:20"}])[0]["start"] == at(day, 14, 45)


def test_active_non_time_reason_and_malformed_rule_do_not_affect_proposals(db_client, seeded_db):
    import json

    with seeded_db.begin() as connection:
        for reason, rule in (("tone", {"after": "16:00"}), ("slot_unavailable", "after")):
            connection.execute(text("""
                INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
                VALUES (:org,:owner,:reason,'[TEST] 잘못된 시간 규칙',CAST(:rule AS jsonb),'active')
            """), {"org": seed.ORG, "owner": seed.TEACHER, "reason": reason, "rule": json.dumps(rule)})
    rid, _ = create(db_client, "consultation")
    with seeded_db.connect() as connection:
        starts = connection.scalars(text("""
            SELECT lower(s.period) FROM consultation_slots s JOIN cards c ON c.id=s.card_id
            WHERE c.request_id=:id ORDER BY s.rank
        """), {"id": rid}).all()
        assert [s.hour for s in starts] == [9, 9, 10]


@pytest.mark.parametrize("sqlstate", ["40P01", "23P01"])
def test_booking_database_collision_errors_become_slot_taken_and_repropose(db_client, seeded_db, sqlstate):
    from psycopg.errors import DeadlockDetected, ExclusionViolation
    from sqlalchemy.exc import OperationalError

    rid, cid, slot = prepare_chosen(db_client)

    def fail(connection, cursor, statement, parameters, context, executemany):
        if "INSERT INTO consultation_bookings" in statement:
            cls, orig = ((OperationalError, DeadlockDetected) if sqlstate == "40P01"
                         else (IntegrityError, ExclusionViolation))
            raise cls(statement, parameters, orig("[TEST] 예약 충돌 주입"))

    event.listen(seeded_db, "before_cursor_execute", fail)
    try:
        response = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER),
                                  json={"version": 1, "slot_id": slot["id"]})
    finally:
        event.remove(seeded_db, "before_cursor_execute", fail)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SLOT_TAKEN"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM consultation_bookings")) == 0
        assert connection.scalar(text("SELECT count(*) FROM approvals")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='booked'")) == 0
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "needs_info"
        assert connection.scalar(text("SELECT status FROM consultation_slots WHERE id=:id"), {"id": slot["id"]}) == "discarded"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='slot_conflict_reproposed'"),
                                 {"id": rid}) == 1


def test_preferred_candidates_use_closest_available_times_when_no_overlap(seeded_db):
    day = future_day()
    with seeded_db.begin() as connection:
        early = find(connection, day)
        assert early[0]["start"] == at(day, 9)
        result = slots.find_consult_slots(connection, seed.TEACHER, day, org_id=seed.ORG,
                                   rules=[{"before": "12:00"}],
                                   preference={"date_from": str(day), "date_to": str(day), "after": "16:00", "before": "17:00"})
        assert [s["start"] for s in result] == [at(day, 11, 30), at(day, 11), at(day, 10, 30)]


def test_actual_postgres_error_recovers_savepoint_and_commits_reproposal(db_client, seeded_db, monkeypatch):
    from app.modules.consultations import bookings

    rid, cid, slot = prepare_chosen(db_client)

    def failed_lock(connection, selected):
        connection.execute(text("DO $$ BEGIN RAISE EXCEPTION '[TEST] exclusion' USING ERRCODE='23P01'; END $$"))

    monkeypatch.setattr(bookings, "lock_resources", failed_lock)
    response = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER),
                              json={"version": 1, "slot_id": slot["id"]})
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SLOT_TAKEN"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": rid}) == "needs_info"
        assert connection.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='slot_conflict_reproposed'"),
                                 {"id": rid}) == 1
        assert connection.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id AND round=2"),
                                 {"id": cid}) == 3


def test_simultaneous_parent_checks_only_hold_one_overlapping_candidate(db_client, seeded_db):
    requests = [create(db_client, "consultation")[0] for _ in range(2)]
    pairs = [(rid, db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["consultation"]["slots"][0])
             for rid in requests]
    barrier = Barrier(2)

    def meet(connection, cursor, statement, parameters, context, executemany):
        if "pg_advisory_xact_lock" in statement and str(parameters.get("key", "")).startswith("consult:staff:"):
            barrier.wait(timeout=10)

    def check(pair):
        rid, slot = pair
        return db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                              json={"slot_ids": [slot["id"]]})

    event.listen(seeded_db, "before_cursor_execute", meet)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(check, pairs))
    finally:
        event.remove(seeded_db, "before_cursor_execute", meet)
    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    assert next(r for r in responses if r.status_code == 409).json()["error"]["code"] == "SLOT_TAKEN"
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM consultation_slots WHERE status='chosen_by_parent'")) == 1


def test_first_candidates_follow_preference_written_in_request_body(db_client, seeded_db):
    """'다음 주 오후 4시 이후'라고 쓴 상담 요청은 첫 후보부터 그 시간대로 나온다(T04 4.1 선호 시간)."""
    response = db_client.post(BASE + "/requests", headers=auth(seed.PARENT), json={
        "client_request_id": str(uuid4()), "type": "consultation", "child_id": str(seed.CHILD),
        "body": "[TEST] 다음 주에 대면으로 상담하고 싶어요. 평일 오후 4시 이후가 좋아요."})
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    today = datetime.now(KST).date()
    next_monday = today + timedelta(days=7 - today.weekday())
    with seeded_db.connect() as connection:
        starts = [s.astimezone(KST) for s in connection.scalars(text("""
            SELECT lower(s.period) FROM consultation_slots s JOIN cards c ON c.id=s.card_id WHERE c.request_id=:id
        """), {"id": rid}).all()]
    assert len(starts) == 3
    assert all(s.hour >= 16 and next_monday <= s.date() < next_monday + timedelta(days=7) for s in starts)


@pytest.fixture
def owners(monkeypatch):
    """03·08·09의 경계만 대역. 잠금과 시간표는 실제 PG를 쓴다."""
    from app.modules.requests.agent_stub import new_card

    def reader(table):
        def get(conn, org_id, key, *, lock=False):
            clause = " FOR NO KEY UPDATE" if lock else ""
            row = conn.execute(text(f"SELECT * FROM {table} WHERE org_id=:org AND id=:id" + clause),
                               {"org": org_id, "id": key}).mappings().one()
            return dict(row)
        return get

    request = reader("requests")
    reviews = []

    def save_card(conn, org_id, dispatch_id, draft):
        req = request(conn, org_id, dispatch_id)
        kind = "reply_draft" if draft.kind == "needs_info" else draft.kind
        cid = new_card(conn, req, kind, seed.TEACHER, draft.payload)["id"]
        reviews.append((draft, cid))
        return cid

    def dispatch(conn, org_id, key, *, lock=False):
        return dict(work_type="consultation", status="open", source_id=str(key), followup_request_id=None,
                    classroom_id=seed.CLASS_STAR, child_id=seed.CHILD)

    def consult_requests(conn, org_id, scope):
        return conn.execute(text("""
            SELECT id FROM requests WHERE org_id=:org AND classroom_id=:room AND child_id=:child
              AND type='consultation' AND requester_id=coalesce(CAST(:parent AS uuid),requester_id)
        """), dict(org=org_id, room=scope.classroom_id, child=scope.child_id, parent=scope.guardian_id)).mappings()

    def messages(conn, org_id, rid):
        return [{"sender_role": "parent", "body": request(conn, org_id, rid)["body"]},
                {"sender_role": "teacher", "body": "[TEST] 오전"}]

    for name, methods in {
        "requests.ports": dict(get_request=request, messages=messages, consult_requests=consult_requests),
        "orchestration.store": dict(get_dispatch=dispatch),
        "cards.ports": dict(get_card=reader("cards")),
        "cards.commands": dict(save_card=save_card),
    }.items():
        monkeypatch.setitem(sys.modules, "app.modules." + name, SimpleNamespace(**methods))
    return reviews


def new_request(conn):
    return conn.scalar(text("""
        INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,status,assignee_id)
        VALUES (:org,:class,:child,:parent,:key,'consultation','[TEST] 오후 상담','needs_info',:teacher) RETURNING id
    """), {"org": seed.ORG, "class": seed.CLASS_STAR, "child": seed.CHILD, "parent": seed.PARENT,
           "key": str(uuid4()), "teacher": seed.TEACHER})


def candidates(conn, rid, day=None):
    scope = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(), seed.TEACHER, seed.CHILD, seed.PARENT)
    return ports.consult_slots(conn, seed.ORG, scope, day or future_day(), rid)


def save_result(conn, rid, rows):
    draft = CardDraft("consult_slots" if rows else "needs_info", "consultation",
                      {"slots": rows} if rows else {"text": "다른 가능한 날짜를 알려 주세요."}, seed.CHILD)
    cid = commands.save_proposal(conn, seed.ORG, rid, draft)
    return cid, conn.scalars(text("SELECT id FROM consultation_slots WHERE card_id=:id ORDER BY rank"), {"id": cid}).all()


def offer(conn):
    rid = new_request(conn)
    rows = candidates(conn, rid)
    cid, ids = save_result(conn, rid, rows)
    return rid, cid, ids


def test_a_empty_day_asks_for_another_day_without_holding(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid = new_request(conn)
        saturday = future_day() + timedelta(days=(5-future_day().weekday()) % 7)
        rows = candidates(conn, rid, saturday)
        cid, ids = save_result(conn, rid, rows)
        assert rows == ids == [] and len(owners) == 1
        conn.execute(text("UPDATE requests SET body=:body WHERE id=:id"), {"body": f"[TEST] {saturday}", "id": rid})
        assert candidates(conn, rid, future_day()) == []
        draft, linked = owners[0]
        assert linked == cid and draft.kind == "needs_info" and "다른" in draft.payload["text"]
        assert conn.scalar(text("SELECT kind FROM cards WHERE id=:id"), {"id": cid}) == "reply_draft"
        for table in ("consultation_slots", "agent_holds", "consultation_bookings"):
            assert not conn.scalar(text(f"SELECT count(*) FROM {table}"))


def test_a_search_inside_transaction_never_calls_ai_and_idempotent_three_half_hours(seeded_db, owners, monkeypatch):
    monkeypatch.setattr(slots, "read_preference", lambda *_: pytest.fail("[TEST] 트랜잭션 안에서 AI를 불렀어요"))
    with seeded_db.begin() as conn:
        rid = new_request(conn)
        rows = candidates(conn, rid)
        assert len(rows) == 3 and all(r["start"].astimezone(KST).hour >= 12 for r in rows)
        assert not conn.scalar(text("SELECT count(*) FROM consultation_slots"))
        cid, ids = save_result(conn, rid, rows)
        assert len(owners) == 1 and owners[0][0].kind == "consult_slots" and owners[0][1] == cid
        assert owners[0][0].payload == {}
        with pytest.raises(ApiError, match="VALIDATION_FAILED"):
            commands.save_slots(conn, seed.ORG, cid, rows + rows[:1])
        assert commands.save_slots(conn, seed.ORG, cid, rows) == ids
        assert conn.execute(text("""
            SELECT id,round,rank,upper(period)-lower(period) FROM consultation_slots ORDER BY rank
        """)).all() == [(sid, 1, i, timedelta(minutes=30)) for i, sid in enumerate(ids, 1)]


def test_a_new_round_discard_keeps_ids_and_avoids_previous_times(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid, cid, old = offer(conn)
        new = commands.repropose_slots(conn, seed.ORG, cid, candidates(conn, rid))
        assert len(new) == 3
        assert conn.execute(text("SELECT id,round,status FROM consultation_slots ORDER BY round,rank")).all() == (
            [(sid, 1, "discarded") for sid in old] + [(sid, 2, "proposed") for sid in new])
        assert conn.scalar(text("SELECT count(DISTINCT period) FROM consultation_slots")) == 6


def test_a_other_org_room_or_new_busy_block_cannot_replace_existing_slots(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid, cid, ids = offer(conn)
        other = conn.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        room = conn.scalar(text("INSERT INTO rooms(org_id,name) VALUES (:org,'[TEST] 방') RETURNING id"), {"org": other})
        row = candidates(conn, rid)[0]
        with pytest.raises(ApiError, match="SLOT_TAKEN"):
            commands.repropose_slots(conn, seed.ORG, cid, [dict(row, room_id=room)])
        conn.execute(text("""
            INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            VALUES (:org,:teacher_id,tstzrange(:start,:end,'[)'),'meeting')
        """), dict(row, org=seed.ORG))
        with pytest.raises(ApiError, match="SLOT_TAKEN"):
            commands.repropose_slots(conn, seed.ORG, cid, [row])
        assert conn.scalars(text("SELECT id FROM consultation_slots WHERE status='proposed' ORDER BY rank")).all() == ids


def test_a_expired_choice_rejected_even_before_sweep(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid, cid, ids = offer(conn)
        commands.choose_slots(conn, seed.ORG, cid, ids[:1], seed.PARENT)
        conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:rid"), {"rid": rid})
        conn.execute(text("UPDATE consultation_slots SET chosen_at=now()-interval '24 hours' WHERE id=:id"), {"id": ids[0]})
        with pytest.raises(ApiError, match="SLOT_NOT_CHOSEN"):
            commands.book_slot(conn, seed.ORG, rid, ids[0], seed.TEACHER)
        commands.expire_slots(conn, seed.ORG, cid)
        assert conn.execute(text("SELECT status,chosen_at FROM consultation_slots WHERE id=:id"),
                            {"id": ids[0]}).one() == ("proposed", None)


def test_a_reassignment_rechecks_chosen_slots_and_resets_survivors(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid, cid, ids = offer(conn)
        commands.choose_slots(conn, seed.ORG, cid, ids[:2], seed.PARENT)
        conn.execute(text("UPDATE cards SET assignee_id=:t WHERE id=:id"), {"t": seed.TEACHER_OTHER, "id": cid})
        conn.execute(text("""
            INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
            SELECT org_id,:t,period,'meeting' FROM consultation_slots WHERE id=:id
        """), {"t": seed.TEACHER_OTHER, "id": ids[0]})
        assert commands.reassign_slots(conn, seed.ORG, cid) == (1, True)
        assert conn.execute(text("""
            SELECT id,teacher_id,chosen_at FROM consultation_slots WHERE status='proposed' ORDER BY rank
        """)).all() == [(i, seed.TEACHER_OTHER, None) for i in ids[1:]]


def test_a_only_assigned_teacher_books_parent_choice(seeded_db, owners):
    with seeded_db.begin() as conn:
        rid, cid, ids = offer(conn)
        with pytest.raises(ApiError, match="FORBIDDEN_ROLE"):
            commands.choose_slots(conn, seed.ORG, cid, ids[:1], seed.PARENT_OTHER)
        commands.choose_slots(conn, seed.ORG, cid, ids[:1], seed.PARENT)
        conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:id"), {"id": rid})
        with pytest.raises(ApiError, match="FORBIDDEN_ROLE"):
            commands.book_slot(conn, seed.ORG, rid, ids[0], seed.DIRECTOR)
        assert not conn.scalar(text("SELECT count(*) FROM consultation_bookings"))
        bid = commands.book_slot(conn, seed.ORG, rid, ids[0], seed.TEACHER)
        scope = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, future_day(), seed.TEACHER, seed.CHILD)
        assert [row["id"] for row in ports.consult_history(conn, seed.ORG, scope)] == [bid]
        assert ports.consult_history(conn, seed.ORG, replace(scope, child_id=seed.CHILD_OTHER)) == []


def test_a_two_concurrent_bookings_only_one_wins(seeded_db, owners):
    with seeded_db.begin() as conn:
        offers = [offer(conn) for _ in range(2)]
        # 이전에 같은 시간 선택이 두 건 남은 경우를 재현한다.
        for rid, _, ids in offers:
            conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:id"), {"id": rid})
            conn.execute(text("UPDATE consultation_slots SET status='chosen_by_parent',chosen_at=now() WHERE id=:id"),
                         {"id": ids[0]})
    barrier = Barrier(2)

    def confirm(offer):
        with seeded_db.begin() as conn:
            barrier.wait(10)
            try:
                commands.book_slot(conn, seed.ORG, offer[0], offer[2][0], seed.TEACHER)
            except ApiError as error:
                return error.code
            return "ok"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(confirm, offers)) == ["SLOT_TAKEN", "ok"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM consultation_bookings")) == 1
        assert conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE status='confirmed'")) == 1


@pytest.mark.parametrize("day", ["2026-02-16", "2026-03-02", "2026-05-05", "2026-06-03"])
def test_public_table_has_no_consultation_candidates_without_env(seeded_db, monkeypatch, day):
    from app.core.config import load_settings
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(schedule, "settings", load_settings())
    now = datetime(2026, 1, 2, tzinfo=KST)
    with seeded_db.connect() as connection:
        assert slots.find_consult_slots(connection, seed.TEACHER, datetime.fromisoformat(day).date(),
                                        org_id=seed.ORG, now=now) == []
        assert slots.find_consult_slots(connection, seed.TEACHER, datetime(2026, 2, 19).date(),
                                        org_id=seed.ORG, now=now)
