"""[TEST] 나눠 쓴 두 상담의 예약과 원문 조각·날짜 보존을 확인해요."""
import json

from sqlalchemy import text

from app.mock import seed
from app.modules.requests import commands
from tests.integration.db.test_a_reply import ORG, run_all, start
from tests.integration.db.test_second_consult import Items, asks, book, go_on, offered, quiet as quiet

FIRST = "[TEST] 놀이 적응 이야기를 상담하고 싶어요."
SECOND = "[TEST] 아버지도 다른 건으로 별도 면담을 원해요."
QUESTION = "[TEST] 물병은 몇 개 가져가나요?"
TIME = "[TEST] 오전 열 시 이후로 부탁드려요."


def drain(engine, rid, model):
    # 작업 큐처럼 새 글에 밀린 옛 판부터 최신 판까지 실행해요.
    for _ in range(8):
        with engine.connect() as conn:
            pending = conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:r AND seq IS NULL AND status='open'"), dict(r=rid))
        if not pending:
            return
        run_all(engine, rid, model)
    raise AssertionError("[TEST] 새 판이 끝나지 않았어요")


def append(engine, rid, body):
    with engine.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, body)


def test_separate_messages_both_book_and_the_moved_one_stays_single(seeded_db, db_client):
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", FIRST)
        commands.append_message(conn, ORG, rid, seed.PARENT, SECOND)
    drain(seeded_db, rid, Items((FIRST, dict(continues=False)), (SECOND, dict(continues=False))))
    row, = asks(db_client)
    second = go_on(db_client, row)
    first_at = book(db_client, seeded_db, rid)
    drain(seeded_db, second, Items(SECOND))
    assert first_at != book(db_client, seeded_db, second)
    append(seeded_db, rid, "[TEST] 잘 알았어요.")
    drain(seeded_db, rid, Items(("[TEST] 잘 알았어요.", dict(continues=True))))
    assert not asks(db_client)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:r AND followup_request_id IS NOT NULL"),
                           dict(r=rid)) == 1


def test_unread_messages_are_all_split_and_intervening_question_is_not_copied(seeded_db, db_client):
    with seeded_db.begin() as conn:
        rid = start(conn, "inquiry", QUESTION)
        commands.append_message(conn, ORG, rid, seed.PARENT, FIRST)
        commands.append_message(conn, ORG, rid, seed.PARENT, QUESTION)
        commands.append_message(conn, ORG, rid, seed.PARENT, TIME)
    drain(seeded_db, rid, Items((QUESTION, dict(work_type="inquiry")), (FIRST, dict(continues=False)),
                                 (QUESTION, dict(work_type="inquiry")), (TIME, dict(continues=True))))
    row, = asks(db_client)
    second = go_on(db_client, row)
    with seeded_db.connect() as conn:
        assert [m["body"] for m in commands.messages(conn, ORG, second)] == [f"{FIRST}\n{TIME}"]
        flags = conn.scalar(text("SELECT detail->'flags' FROM events WHERE request_id=:r AND detail->>'dispatch_id'=(SELECT dispatch_id::text FROM agent_reviews WHERE id=:d) AND detail ? 'flags'"),
                            dict(r=rid, d=row["id"]))
        assert len(flags["consultation_spans"]) == 2


def test_prior_date_and_new_time_reach_time_reader_together(seeded_db, db_client):
    from app.core.schedule import KST, school_day
    from datetime import datetime, timedelta
    day = datetime.now(KST).date() + timedelta(days=3)
    while not school_day(day):  # 공휴일에는 상담 시간을 내지 않아요
        day += timedelta(days=1)
    first = f"[TEST] {day.isoformat()}에 상담하고 싶어요."
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", first)
    drain(seeded_db, rid, Items((first, dict(continues=False))))
    append(seeded_db, rid, TIME)
    original, seen = Items((first, dict(continues=False)), (TIME, dict(continues=True))), []

    class Reader:
        def json(self, system, user):
            data = json.loads(user)
            if "request_type" in data:
                return original.json(system, user)
            if "text" in data:
                seen.append(data["text"])
                return dict(date_from=str(day), date_to=str(day), after="10:00")
            return {}

    drain(seeded_db, rid, Reader())
    assert seen and all(first in body and TIME in body for body in seen)
    assert offered(db_client, rid) and all(str(at)[:10] == str(day) for _, at in offered(db_client, rid))


def test_kept_second_ask_does_not_let_the_ai_skip_the_first(seeded_db, db_client):
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", f"{FIRST} {SECOND}")
    drain(seeded_db, rid, Items(FIRST, SECOND))
    assert offered(db_client, rid) and len(asks(db_client)) == 1
    append(seeded_db, rid, QUESTION)
    # B의 검토만 남았는데 AI가 A를 빼먹은 계획은 전체 계획으로 받아들이면 안 돼요.
    drain(seeded_db, rid, Items((QUESTION, dict(work_type="inquiry"))))
    left = [row["request_preview"] for row in asks(db_client)]
    assert offered(db_client, rid) and left.count(SECOND) == 1
    assert left.count(QUESTION) == 1


def test_a_plan_fully_claimed_by_old_reviews_finishes(seeded_db, db_client, monkeypatch):
    from app.modules.orchestration import entry
    from agents.graphs import role_worker
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", f"{FIRST} {SECOND}")
    drain(seeded_db, rid, Items(FIRST, SECOND))
    append(seeded_db, rid, SECOND)
    grouped, original = [], role_worker.consultation_items

    def all_claimed(initial, body, *args, **kwargs):
        result = original(initial, body, *args, **dict(kwargs, kept=[
            (item.work_type, *item.evidence_span) for item in initial]))
        grouped.append(result[0])
        return result

    monkeypatch.setattr(entry, "consultation_items", all_claimed)
    drain(seeded_db, rid, Items(FIRST, (SECOND, dict(continues=True))))
    assert grouped and grouped[0] == {}
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT 1 FROM agent_dispatch WHERE incident_id=:r AND status='open'"), dict(r=rid))
        assert commands.get_request(conn, ORG, rid)["status"] in ("needs_info", "awaiting_review")
    assert len(asks(db_client)) == 1


def test_one_quote_across_two_messages_keeps_one_consult_with_both_places(seeded_db, db_client):
    with seeded_db.begin() as conn:
        rid = start(conn, "consultation", FIRST)
        commands.append_message(conn, ORG, rid, seed.PARENT, SECOND)
    together = f"{FIRST}\n{SECOND}"
    drain(seeded_db, rid, Items(together))
    with seeded_db.connect() as conn:
        row, = conn.execute(text("""SELECT d.evidence_start,d.evidence_end,e.detail->'flags' AS flags
            FROM agent_dispatch d JOIN events e ON e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags'
            WHERE d.incident_id=:r AND d.seq IS NOT NULL"""), dict(r=rid)).all()
    assert (row.evidence_start, row.evidence_end) == (0, len(FIRST))
    assert len(row.flags["consultation_spans"]) == 2 and offered(db_client, rid)
