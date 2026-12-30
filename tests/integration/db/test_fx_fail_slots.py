"""[TEST] A의 상담 후보·빈 날·장애가 접수 판마다 실제 검토 한 건으로 이어지는지 확인한다."""

from unittest.mock import Mock, patch

import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_reply import model, run, run_all
from tests.integration.db.test_a_sources import ORG, upload
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_fx_fail_replies import COLOR, FIRST, cite, links, request, split


def run_parts(engine, rid, proposal):
    results, save = [], entry._save

    def capture(*args):
        results.append(args[3])
        return save(*args)

    with patch.object(entry, "_save", capture):
        run_all(engine, rid, proposal)
    return tuple(results)


@pytest.fixture
def schedule(monkeypatch):
    original = entry.owner_ports
    slots = Mock(wraps=original().schedule.consult_slots)

    def owners(*args, **kwargs):
        ports = original(*args, **kwargs)
        ports.schedule.consult_slots = slots
        return ports

    monkeypatch.setattr(entry, "owner_ports", owners)
    return slots


@pytest.mark.parametrize("mode,attempts", [("slots", 1), ("empty", 1), ("error", 1), ("timeout", 2)])
def test_one_consultation_one_result(seeded_db, schedule, mode, attempts):
    day = future_day()
    first = f"[TEST] {day} 15시에 상담을 신청해요."
    second = f"겹치면 {day} 오후 다른 시간도 알려 주세요."
    rid = request(seeded_db, first, kind="consultation")
    with seeded_db.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, second)
    if mode == "empty":
        schedule.return_value = []
    elif mode != "slots":
        schedule.side_effect = TimeoutError if mode == "timeout" else RuntimeError
    run_all(seeded_db, rid, split(first, dict(work_type="consultation", quote=second, continues=True), kind="consultation"))  # 새 글에 밀린 첫 판은 건너뛴다
    results = run_parts(seeded_db, rid, split(first, dict(work_type="consultation", quote=second, continues=True), kind="consultation"))
    assert schedule.call_count == attempts
    with seeded_db.connect() as conn:
        row, = links(conn, rid)
        assert (row.evidence_start, row.evidence_end) == (0, len(first))
        flags = conn.scalar(text("""SELECT e.detail->'flags' FROM events e JOIN agent_dispatch d
            ON e.detail->>'dispatch_id'=d.id::text WHERE d.incident_id=:id AND d.seq=1
              AND e.detail ? 'flags' ORDER BY e.id DESC LIMIT 1"""), dict(id=rid))
        assert [f"{first}\n{second}"[a:b] for a, b in flags["consultation_spans"]] == [first, second]
        assert len(commands.messages(conn, ORG, rid)) == 2
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id=:id"), dict(id=rid))
        count = conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid))
        assert count == 1
        if mode in ("error", "timeout"):
            assert row.kind == "needs_info" and row.status == "failed" and row.card_id
            assert [h.code for r in results for h in r.holds] == ["H2"]
            assert not any(r.reports for r in results)
        elif mode == "empty":
            assert row.kind == "needs_info" and row.card_id and row.status == "done"
            assert row.payload["text"] == "맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요."
        else:
            assert row.kind == "consult_slots" and row.status == "done"
            assert 1 <= conn.scalar(text("""
                SELECT count(*) FROM consultation_slots WHERE card_id=:cid AND status='proposed'
            """), dict(cid=row.card_id)) <= 3


def test_inquiry_and_consultation_followup_remain_independent(seeded_db, monkeypatch, schedule):
    ask = "[TEST] 상담을 신청합니다. 가능한 시간을 알려 주세요."
    rid = request(seeded_db, FIRST, ask)
    upload(f"한뼘공방 {COLOR}")
    model(monkeypatch, lambda data: dict(text=COLOR, evidence=[cite(data, COLOR)]))
    run_all(seeded_db, rid, split(FIRST, dict(quote=ask, work_type="consultation")))
    with seeded_db.connect() as conn:
        rows = links(conn, rid)
        assert [(row.kind, bool(row.card_id)) for row in rows] == [("reply_draft", True), ("consult_slots", False)]
        assert not conn.scalar(text("""
            SELECT 1 FROM agent_dispatch WHERE incident_id=:id AND followup_request_id IS NOT NULL
        """), dict(id=rid))
        assert len(commands.messages(conn, ORG, rid)) == 1
    again = request(seeded_db, ask, kind="consultation")
    run(seeded_db, again, split(ask, kind="consultation"))
    assert [c.args[-1] for c in schedule.call_args_list] == [rid, again]


def test_same_condition_in_new_parent_message_is_a_new_input(seeded_db, schedule):
    ask = "[TEST] 상담을 신청합니다. 가능한 시간을 알려 주세요."
    rid = request(seeded_db, ask, kind="consultation")
    run(seeded_db, rid, split(ask, kind="consultation"))
    with seeded_db.begin() as conn:
        mid = commands.append_message(conn, ORG, rid, seed.PARENT, ask)
    run_all(seeded_db, rid, split(ask, dict(work_type="consultation", quote=ask, continues=True), kind="consultation"))
    assert schedule.call_count == 2
    with seeded_db.connect() as conn:
        reviews = conn.execute(text("""
            SELECT input_version,status FROM agent_reviews WHERE incident_id=:id ORDER BY input_version
        """), dict(id=rid)).all()
        assert len(reviews) == 2 and reviews[0].input_version < mid and reviews[1].input_version == mid
        assert [r.status for r in reviews] == ["rejected", "pending"]
        assert len(commands.messages(conn, ORG, rid)) == 2


def test_two_distinct_dates_are_offered_in_their_own_requests(seeded_db, monkeypatch, schedule):
    from datetime import timedelta

    from app.core.schedule import KST, working_day
    from app.modules.consultations import slots

    day = future_day()
    later = day + timedelta(days=1)
    while not working_day(later):
        later += timedelta(days=1)
    first = f"[TEST] {day}에 면담해요."
    second = f"{later}에도 별도 상담을 신청합니다."
    rid = request(seeded_db, first, second, kind="consultation")

    def read_preference(body, now, fallback=None, **_):
        wished = str({first: day, second: later}[body.strip()])
        return slots.checked_preference(dict(date_from=wished, date_to=wished))

    monkeypatch.setattr(slots, "read_preference", read_preference)
    run(seeded_db, rid, split(first, dict(work_type="consultation", quote=second, continues=False), kind="consultation"))
    # 두 상담은 동시에 찾으니 부른 차례는 정해져 있지 않아요. 어느 요청에 어느 날이 붙는지는 아래에서 봐요.
    assert sorted(call.args[-2] for call in schedule.call_args_list) == [day, later]
    with seeded_db.connect() as conn:
        one, two = links(conn, rid)
        assert one.card_id and not two.card_id
        key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq=2"), dict(id=rid))
    with seeded_db.begin() as conn:  # 다른 날 상담은 담임이 이어 가면 자기 요청에서 그날 시간을 보인다
        again = commands.create_followup(conn, ORG, key, seed.TEACHER)
    run(seeded_db, again, split(second, kind="consultation"))
    with seeded_db.connect() as conn:
        for request_id, expected in ((rid, day), (again, later)):
            times = conn.scalars(text("""
                SELECT lower(s.period) FROM consultation_slots s JOIN cards c ON c.id=s.card_id
                WHERE c.request_id=:id AND s.status='proposed'
            """), dict(id=request_id)).all()
            assert 1 <= len(times) <= 3 and {t.astimezone(KST).date() for t in times} == {expected}
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings"))
