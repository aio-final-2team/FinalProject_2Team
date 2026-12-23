"""[TEST] 검색·예약·영상·통학·경합의 요약에 본문과 위치를 남기지 않는다."""

import logging
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from psycopg.errors import DeadlockDetected, ExclusionViolation
from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError

from agents.graphs import gather, note_gather
from app.api.schemas.bus import PositionIn
from app.core import bus as rules, users
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.bus import bus
from app.modules.consultations import bookings, slots, video
from app.modules.requests import commands
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth

from tests.integration.db.test_a_reviews import database as database

ORG = seed.ORG
PRIVATE = "[TEST] 민감 상담 내용"


@pytest.fixture(scope="module")
def seeded_db(database):
    """한 원을 쓰고 요청 ID나 이력 시작점으로 이번 호출만 대조한다."""
    return database


def recorded(engine, key):
    with engine.connect() as conn:
        rows = list(conn.scalars(text("""SELECT detail FROM events WHERE org_id=:org AND detail ? :key
                                          ORDER BY id"""), dict(org=ORG, key=key)))
    assert PRIVATE not in str(rows)
    return rows


@pytest.mark.parametrize("note", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_gather_counts_only(seeded_db, note, failed):
    prior = len(recorded(seeded_db, "dedup_skips"))
    model = Mock()
    call = dict(tool="documents", args={"query": PRIVATE})
    model.json.side_effect = [{"calls": [call, call]}, {"calls": [], "done": True}]
    tools = SimpleNamespace(org_id=ORG, req={"id": seed.REQUEST_COUGH, "org_id": ORG},
                            specs=lambda: [{"name": "documents"}], call=Mock())
    tools.call.return_value = [dict(chunk_id=77, score=1, content=PRIVATE)]
    if failed:
        tools.call.side_effect = RuntimeError(PRIVATE)
    if note:
        result = note_gather.gather(PRIVATE, "2026-12-17", PRIVATE, tools, model)
    else:
        result = gather.gather(PRIVATE, tools, model)
    assert (result is None) == failed
    row, = recorded(seeded_db, "dedup_skips")[prior:]
    assert row["feature"] == ("daily_note" if note else "reply")
    assert (row["rounds"], row["calls"], row["dedup_skips"], row["selected_chunks"]) == (
        (1, 1, 0, 0) if failed else (2, 1, 1, 1))


def test_video_denials_and_ticket(seeded_db, caplog):
    prior = len(recorded(seeded_db, "offset_band"))
    now = datetime.now(KST)
    bid, rid = booking(SimpleNamespace(engine=seeded_db), now)
    teacher = users.get_user(seed.TEACHER)
    video.change_mode(teacher, bid, "video", now=now - timedelta(hours=1))
    caplog.set_level(logging.INFO)
    result = video.join(teacher, bid, now=now)
    for user, minute in [(teacher, -11), (teacher, 61), (users.get_user(seed.TEACHER_OTHER), 0)]:
        with pytest.raises(ApiError):
            video.join(user, bid, now=now + timedelta(minutes=minute))
    row, = recorded(seeded_db, "offset_band")[prior:]
    assert row["booking_match"] and not row["denied"] and not row["expired"]
    assert row["offset_band"] == "scheduled" and row["ticket_issued"]
    logs = [r.message for r in caplog.records if "denied_count=1" in r.message]
    assert len(logs) == 3 and "expired=True" in logs[1] and "offset_band=unknown" in logs[2]
    assert result["room_url"] not in str(row) + caplog.text and str(rid) not in str(logs)


def test_rejection_compares_only_structured_slots(seeded_db, db_client):
    prior = len(recorded(seeded_db, "preference_source"))
    rid, (cid,), _ = prepare(seeded_db, "consultation")
    with seeded_db.connect() as conn:
        slot = conn.scalar(text("SELECT min(id) FROM consultation_slots WHERE card_id=:id"), dict(id=cid))
    choice = db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT), json=dict(slot_ids=[slot]))
    assert choice.status_code == 200
    assert decide(db_client, cid, "reject", reason_code="slot_unavailable", reason_text=PRIVATE).status_code == 200
    initial, new = recorded(seeded_db, "preference_source")[prior:]
    # 이 준비 코드는 희망 없이 하루만 조회해요. 새 후보는 그 하루를 이어 써요.
    assert initial["preference_source"] == "default" and new["preference_source"] == "current"
    assert initial["compared_count"] == 0 and new["compared_count"] == 3
    assert new["repeated_condition_count"] == 0


@pytest.mark.parametrize("explicit,source", [(None, "memory"), ({"after": "10:00"}, "current")])
def test_legacy_preference_one_per_batch(seeded_db, monkeypatch, explicit, source):
    prior = len(recorded(seeded_db, "preference_source"))
    from app.modules.memories import memories
    from app.modules.requests import agent_stub

    monkeypatch.setattr(slots, "read_preference", lambda *_: explicit)
    monkeypatch.setattr(memories, "load_preferences", lambda *_: [{"structured": {"after": "11:00"}}])
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), design="legacy", type="consultation",
                                  trace_id="[TEST]", client_request_id=str(uuid4()), child_id=seed.CHILD, body=PRIVATE)
    agent_stub.run_request(req["id"])
    row, = recorded(seeded_db, "preference_source")[prior:]
    assert row["preference_source"] == source and row["compared_count"] == 0


def test_bus_final_stop_no_positions(seeded_db, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    user = users.get_user(seed.TEACHER)
    route = next(r for r in bus.routes(user)["items"] if r["id"] == seed.BUS_ROUTE)
    ride = bus.start(user, seed.BUS_ROUTE, "inbound")["id"]
    tick = datetime.now(KST)
    monkeypatch.setattr(rules, "now", lambda: tick)
    bus.update(user, ride, PositionIn(latitude=35.123456, longitude=127.123456))
    for stop in route["stops"]:
        tick += timedelta(minutes=1)
        result = bus.update(user, ride, PositionIn(latitude=stop["latitude"], longitude=stop["longitude"]))
    assert result["status"] == "ended"
    row, = [r.message for r in caplog.records if "eta_error_band=" in r.message]
    assert str(ride) in row and "missing_alert_count=" in row and "eta_error_band=unknown" not in row
    assert "35.123456" not in row and "127.123456" not in row and PRIVATE not in row


@pytest.mark.parametrize("failure", [ExclusionViolation, DeadlockDetected])
def test_booking_constraint_only(seeded_db, caplog, failure):
    conn = Mock()
    # 지난 시각·담임 일정·겹친 예약 확인을 지나 마지막 저장에서만 제약에 걸려요.
    conn.scalar.side_effect = [False, False, False, IntegrityError("", {}, failure(PRIVATE))]
    start = datetime.now(KST)
    slot = dict(teacher_id=seed.TEACHER, room_id=uuid4(), id=1, org_id=ORG,
                period=SimpleNamespace(lower=start, upper=start + timedelta(minutes=30)))
    with pytest.raises(ApiError):
        bookings.book_slot(conn, slot, request_id=uuid4(), confirmed_by=seed.TEACHER)
    assert ("operation=booking constraint_code=23P01 conflict_count=1" in caplog.text) == (failure == ExclusionViolation)
    assert PRIVATE not in caplog.text


def test_intake_conflict_not_preexisting(seeded_db, caplog):
    user = users.get_user(seed.PARENT)
    args = dict(design="legacy", type="inquiry", trace_id="[TEST]", client_request_id=str(uuid4()),
                child_id=seed.CHILD, body=PRIVATE)

    def win_race(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO requests " in statement:
            with seeded_db.begin() as other:
                commands.intake(other, user, **args)

    with seeded_db.begin() as conn:
        event.listen(conn, "before_cursor_execute", win_race)
        assert not commands.intake(conn, user, **args)[1]
        assert not commands.intake(conn, user, **args)[1]
    assert caplog.text.count("operation=intake constraint_code=23505 conflict_count=1") == 1
    assert PRIVATE not in caplog.text


@pytest.mark.parametrize("graph", [False, True])
@pytest.mark.parametrize("failed", [False, True])
def test_fixed_search_counts_real_calls_without_body(seeded_db, monkeypatch, graph, failed):
    from agents.graphs import answer
    from app.modules.documents import answer as service, public_sources, search as sources
    from app.modules.requests import graph_agent

    prior = len(recorded(seeded_db, "dedup_skips"))
    monkeypatch.setattr(answer, "gather_on", lambda: False)
    with seeded_db.connect() as conn:
        req = dict(commands.get_request(conn, ORG, seed.REQUEST_COUGH), body=PRIVATE, type="inquiry")
    chunk = dict(chunk_id=77, score=1, content=PRIVATE)
    lookup = Mock(side_effect=RuntimeError(PRIVATE)) if failed else Mock(return_value=[chunk])
    if graph:
        monkeypatch.setattr(graph_agent, "_request_context", lambda *_: req)
        monkeypatch.setattr(service, "graph_enabled", lambda: True)
        monkeypatch.setattr(service, "daily_note_chunks", lambda *_: [])
        monkeypatch.setattr(service, "daily_record_chunks", lambda *_: [])
        monkeypatch.setattr(public_sources, "question_forecast", lambda *_: None)
        monkeypatch.setattr(sources, "search_documents", lambda *a, **kw: {"chunks": lookup(*a, **kw)})
        if failed:
            with pytest.raises(RuntimeError):
                graph_agent._search_request(req["id"])
        else:
            assert len(graph_agent._search_request(req["id"])) == 4
    else:
        monkeypatch.setattr(answer, "write_answer", lambda question, chunks, *a, **kw: {"count": len(chunks)})
        answer.draft_answer(PRIVATE, lookup, gather_tools=SimpleNamespace(req=req))
    row, = recorded(seeded_db, "dedup_skips")[prior:]
    assert (row["rounds"], row["calls"], row["dedup_skips"], row["selected_chunks"]) == (
        1, 2 if failed else 4, 0, 0 if failed else 4)
    assert row["failed"] is failed
