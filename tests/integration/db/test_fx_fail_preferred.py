"""[TEST] 실제 A 접수와 시간표에서 검증한 하루와 사람이 결정할 후보만 남긴다."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core.schedule import KST, working_day
from app.mock import seed
from app.modules.consultations import slots
from app.modules.requests import commands
from tests import fake_supervisor
from tests.integration.db.test_a_reply import run, run_all
from tests.integration.db.test_a_sources import ORG
from tests.integration.db.test_consultations import at
from tests.integration.db.test_fx_fail_handoff import confirm_once
from tests.integration.db.test_fx_fail_replies import links, request, split
from tests.integration.db.test_fx_fail_slots import schedule as schedule


def label(day):
    return f"{day.month}월 {day.day}일"


def future(offset=4):
    day = datetime.now(KST).date() + timedelta(days=offset)
    while not working_day(day):
        day += timedelta(days=1)
    return day


def check_slots(conn, rid, expected, messages=1):
    row, = [row for row in links(conn, rid) if row.kind == "consult_slots"]
    assert row.kind == "consult_slots" and row.review_status == "pending" and row.card_id
    starts = conn.scalars(text("""
        SELECT lower(period) FROM consultation_slots WHERE card_id=:cid AND status='proposed'
    """), dict(cid=row.card_id)).all()
    assert 1 <= len(starts) <= 3 and {t.astimezone(KST).date() for t in starts} == {expected}
    assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=rid))
    assert len(commands.messages(conn, ORG, rid)) == messages


@pytest.mark.parametrize("mode", ["single", "followed", "no_model", "background"])
def test_korean_date_reaches_schedule_and_saved_proposal(seeded_db, monkeypatch, schedule, mode):
    day = future()
    first = f"[TEST] {label(day)}에 담임을 뵙고 싶어요."
    second = "오후 언제가 좋으세요?"
    if mode == "background":
        first = f"[TEST] 오늘 귀가할 때 이야기한 대로 {label(day)}에 상담 신청해요."
    elif mode == "followed":  # 부탁한 뒤 새 글로 때를 알리면 같은 상담으로 잇고 새 글의 때로 찾는다
        first, second = "[TEST] 담임을 뵙고 싶어요.", f"{label(day)} 오후가 좋아요."
    body = f"{first} {second}"
    proposal = split(dict(quote=body, work_type="consultation", slot_quote=label(day)))
    if mode == "followed":
        proposal = split(first, dict(work_type="consultation", quote=second, continues=True), kind="consultation")
    elif mode == "no_model":
        proposal = None
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)
    rid = request(seeded_db, first if mode == "followed" else body, kind="consultation")
    if mode == "followed":
        with seeded_db.begin() as conn:
            commands.append_message(conn, ORG, rid, seed.PARENT, second)
        run_all(seeded_db, rid, proposal)
    if mode == "followed":
        run_all(seeded_db, rid, proposal)
    else:
        run(seeded_db, rid, proposal)
    assert [c.args[-2] for c in schedule.call_args_list] == [day]
    with seeded_db.connect() as conn:
        check_slots(conn, rid, day, messages=2 if mode == "followed" else 1)


@pytest.mark.parametrize("mode", ["full", "weekend", "outside"])
def test_only_requested_day_then_new_parent_choice(seeded_db, monkeypatch, schedule, mode):
    day = future()
    if mode == "weekend":
        day += timedelta(days=(5 - day.weekday()) % 7)
    elif mode == "full":
        with seeded_db.begin() as conn:
            conn.execute(text("""
                INSERT INTO staff_busy_blocks(org_id,user_id,period,kind)
                VALUES (:org,:teacher,tstzrange(:start,:end,'[)'),'meeting')
            """), dict(org=ORG, teacher=seed.TEACHER, start=at(day, 0), end=at(day + timedelta(days=1), 0)))
    else:
        day = datetime.now(KST).date() + timedelta(days=15)
    first = f"[TEST] {label(day)} 하루만 면담할 수 있을까요?"
    rid = request(seeded_db, first, kind="consultation")
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)
    result, = run(seeded_db, rid, split(first, kind="consultation"))
    assert result.needs_info and not result.holds and not result.reports
    assert [c.args[-2] for c in schedule.call_args_list] == ([] if mode == "outside" else [day])
    with seeded_db.begin() as conn:
        ask, = links(conn, rid)
        assert ask.kind == "needs_info" and ask.card_id and ask.review_status == "pending"
        assert len(commands.messages(conn, ORG, rid)) == 1
        assert not conn.scalar(text("SELECT 1 FROM consultation_slots WHERE card_id=:cid"), dict(cid=ask.card_id))
        other = future(9)
        new = f"[TEST] 대신 {label(other)}로 다시 신청할게요."
        commands.append_message(conn, ORG, rid, seed.PARENT, new)
    run_all(seeded_db, rid, split(first, dict(work_type="consultation", quote=new, continues=True), kind="consultation"))
    assert schedule.call_args.args[-2] == other
    with seeded_db.connect() as conn:
        check_slots(conn, rid, other, messages=2)


def test_handoff_rechecks_same_day_after_teacher_confirmation(seeded_db, monkeypatch, schedule):
    day = future()
    body = f"[TEST] {label(day)}에만 선생님과 면담하고 싶어요."
    rid = request(seeded_db, body)
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)
    _, internal = run(seeded_db, rid, split(body, handoff=dict(needed="consultation", quote=body)))
    assert schedule.call_args.args[-2] == day
    proposed = internal.cards[0].payload["slots"]
    assert proposed and all(s["start"].astimezone(KST).date() == day for s in proposed)
    confirm_once(seeded_db, rid, "consultation", body)
    with seeded_db.connect() as conn:
        linked = conn.execute(text("""
            SELECT followup_request_id FROM agent_dispatch
            WHERE incident_id=:id AND work_type='consultation'
        """), dict(id=rid)).scalar_one()
    run(seeded_db, linked)
    assert [c.args[-2:] for c in schedule.call_args_list] == [(day, rid), (day, linked)]
    with seeded_db.connect() as conn:
        check_slots(conn, linked, day)


@pytest.mark.parametrize("mode", ["weekday", "date", "none"])
def test_first_offer_leaves_out_what_the_parent_ruled_out(seeded_db, monkeypatch, schedule, mode):
    """안 된다고 한 요일·날짜는 첫 후보에 없어요. 글에 먼저 나온 날짜도 AI가 희망이 아니라고 하면 안 써요."""
    day = future(1)
    wish = dict(weekday={"weekdays": [n for n in range(7) if n != day.weekday()]},
                date={"except_dates": [str(day)]}, none={})[mode]
    monkeypatch.setattr(slots, "read_preference", lambda *_, **__: wish)
    body = f"[TEST] {label(day)}은 안 되고 다른 날은 다 괜찮아요. 상담 부탁드려요."
    rid = request(seeded_db, body, kind="consultation")
    run(seeded_db, rid, split(dict(quote=body, work_type="consultation", slot_quote=f"{label(day)}은 안 되고")))
    with seeded_db.connect() as conn:
        card, = [row for row in links(conn, rid) if row.kind == "consult_slots"]
        starts = conn.scalars(text("SELECT lower(period) FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                              dict(id=card.card_id)).all()
    days = {start.astimezone(KST).date() for start in starts}
    assert len(starts) == 3 and (days == {day} if mode == "none" else day not in days)
