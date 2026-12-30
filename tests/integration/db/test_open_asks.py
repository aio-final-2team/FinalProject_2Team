"""[TEST] 접수에 섞인 부탁은 새 글이 와도 담임이 정할 때까지 남고, 보호자가 거두거나 바꿨다고 AI가 읽은 것만 닫힌다."""

import json
from threading import Lock

import pytest
from sqlalchemy import text

from app.core.errors import ApiError
from app.mock import seed
from app.modules.requests import commands
from tests.integration.api.helpers import BASE
from tests.integration.db.test_a_reply import ORG, run_all, start
from tests.integration.db.test_cards import auth
from tests.integration.db.test_second_consult import Items, asks, book, go_on

LUNCH, SCRATCH = "[TEST] 내일 도시락 싸 가나요?", "[TEST] 낮잠 이불이 자꾸 바뀌어서 와요."
MEET, SECOND = "선생님이랑 면담도 하고 싶어요.", "할머니도 따로 통화 상담 원하세요."
THANKS, MORE, OVER, MOVED = "네, 감사합니다.", "[TEST] 물통도 가져가나요?", "그 이야기는 이제 안 하셔도 돼요.", "금요일 5시로 옮겨 주세요."
PLAIN = dict(topic_key="other", urgency="normal", risk_level="normal", intent="ask", child_info=None, out_of_scope_kind=None)
JOBS = {LUNCH: "inquiry", MORE: "inquiry", SCRATCH: "complaint"}
# 접수 종류, 첫 글의 문장들, 담임에게 '이어 가기'로 남는 문장
SHAPES = {"question-and-meeting": ("inquiry", (LUNCH, MEET), MEET), "meeting-under-question": ("inquiry", (MEET,), MEET),
          "meeting-under-complaint": ("complaint", (MEET,), MEET), "complaint-and-meeting": ("complaint", (SCRATCH, MEET), MEET),
          "question-under-meeting": ("consultation", (MEET, LUNCH), LUNCH), "second-meeting": ("consultation", (MEET, SECOND), SECOND)}
every_shape = pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)


class Reader:
    """감독 AI 대역. 문장을 정해 둔 업무로 나누고, 거두거나 바꿨다고 읽은 번호를 그대로 돌려준다."""

    def __init__(self, *parts, marks=None, meanwhile=None, **answer):
        self.parts, self.marks, self.meanwhile, self.answer, self.shown = parts, marks or {}, meanwhile, answer, None

    def json(self, system, user):
        data = json.loads(user)
        if "request_type" in data:  # 상담 희망 시간도 같은 감독 대역을 쓰므로 분류 입력만 기록한다.
            self.shown = data.get("open_asks")
        if self.meanwhile:
            self.meanwhile()
        return dict(PLAIN, **(dict(withdrawn=[], changed=[]) | self.answer), items=[
            dict(PLAIN, work_type=JOBS.get(quote, "consultation"), quote=quote, slot_quote=None)
            | ({"intent": "notice", "work_type": "inquiry"} if quote == THANKS else {}) | self.marks.get(quote, {})
            for quote in self.parts])


def ask(engine, shape, **more):
    kind, parts, _ = shape
    with engine.begin() as conn:
        rid = start(conn, kind, " ".join(parts))
    run_all(engine, rid, Reader(*parts, **more))
    return rid


def say(engine, rid, body):
    with engine.begin() as conn:
        commands.append_message(conn, ORG, rid, seed.PARENT, body)


def add(engine, rid, body, *parts, **answer):
    say(engine, rid, body)
    reader = Reader(*(parts or (body,)), **answer)
    run_all(engine, rid, reader)
    return reader


def left(client, who=seed.TEACHER):
    return [row["request_preview"] for row in asks(client, who)]


def bodies(engine, rid):
    with engine.connect() as conn:
        return [m["body"] for m in commands.messages(conn, ORG, rid)]


def closed(engine, rid):
    with engine.connect() as conn:
        return conn.scalars(text("""
            SELECT detail->>'ask_closed' FROM events WHERE request_id=:id AND action='checked' AND detail ? 'ask_closed' ORDER BY id
        """), dict(id=rid)).all()


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """이어 간 요청의 AI 작업은 시험이 직접 부른다."""
    from app.api.routes import agent_reviews

    monkeypatch.setattr(agent_reviews.jobs, "dispatch_if_a", lambda *_: None)


@every_shape
@pytest.mark.parametrize("later", [THANKS, MORE], ids=["thanks", "another-question"])
@pytest.mark.parametrize("first_reply", [False, True], ids=["before-reply", "after-reply"])
def test_a_new_message_leaves_the_ask(seeded_db, db_client, shape, later, first_reply):
    rid, mine = ask(seeded_db, shape), shape[2]
    if first_reply:
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE cards SET status='done' WHERE request_id=:id"), dict(id=rid))
            req = commands.get_request(conn, ORG, rid, lock=True)
            commands.set_status(conn, req, "approved", action="approved", actor_type="user", actor_id=seed.TEACHER)
            commands.append_message(conn, ORG, rid, seed.TEACHER, "[TEST] 첫 답이에요.")
            commands.set_status(conn, req, "sent_or_booked", action="sent", actor_type="user", actor_id=seed.TEACHER)
    assert left(db_client) == [mine]
    say(seeded_db, rid, later)
    assert left(db_client) == [mine]  # 나누는 동안에도 목록에 있다
    reader = Reader(later)
    run_all(seeded_db, rid, reader)
    # 아직 답이 안 나간 질문도 거둘 수 있게 함께 보여 준다.
    waiting = [LUNCH] if shape is SHAPES["question-and-meeting"] and not first_reply else []
    assert [(row["no"], row["quote"]) for row in reader.shown] == [*enumerate([mine, *waiting], 1)]
    assert left(db_client).count(mine) == 1 and not closed(seeded_db, rid)
    second = go_on(db_client, next(row for row in asks(db_client) if row["request_preview"] == mine))
    assert bodies(seeded_db, second) == [mine] and mine not in left(db_client)  # 뒤에 온 글은 딸려 가지 않는다
    if mine != LUNCH:
        run_all(seeded_db, second, Items(mine))
        book(db_client, seeded_db, second)


@every_shape
def test_a_message_that_arrives_midway_leaves_one_ask(seeded_db, db_client, monkeypatch, shape):
    """담당이 일하는 사이 새 글이 와 그 판을 버려도, 부탁은 옛 판에 남거나 새 판이 이어 받아 하나만 보인다."""
    from agents.graphs import dispatch
    from app.modules.orchestration import entry

    once, sent = Lock(), []

    def interrupted(work):
        def run(ports, event, *args):
            with once:
                if not sent:
                    sent.append(True)
                    say(seeded_db, event.source_id, THANKS)
            return work(ports, event, *args)
        return run

    for module in (dispatch, entry):
        monkeypatch.setattr(module, "run_worker", interrupted(module.run_worker))
    rid = ask(seeded_db, shape)
    assert sent
    run_all(seeded_db, rid, Reader(THANKS))
    assert left(db_client).count(shape[2]) == 1


@every_shape
@pytest.mark.parametrize("answer", [None, "failure", [9], [[1]], [True]], ids=["no-response", "ai-failed", "unknown-no", "nested", "boolean"])
def test_a_failed_reading_closes_nothing(seeded_db, db_client, shape, answer):
    class Broken:
        def json(self, *_):
            if answer == "failure":
                raise RuntimeError("[TEST]")
            return Reader(OVER, withdrawn=answer).json("", "{}") if answer is not None else None

    rid = ask(seeded_db, shape)
    say(seeded_db, rid, OVER)
    run_all(seeded_db, rid, Broken())
    assert left(db_client).count(shape[2]) == 1 and not closed(seeded_db, rid)


@every_shape
@pytest.mark.parametrize("reason", ["withdrawn", "changed"])
def test_an_ai_closed_ask_returns_409(seeded_db, db_client, shape, reason):
    rid, mine = ask(seeded_db, shape), shape[2]
    row, = asks(db_client)
    later = OVER if reason == "withdrawn" else MOVED
    add(seeded_db, rid, later, **{reason: [1]}, marks={later: dict(work_type="inquiry" if reason == "withdrawn" or mine == LUNCH else "consultation", intent="notice" if reason == "withdrawn" else "ask")})
    assert mine not in left(db_client) and closed(seeded_db, rid) == [reason]
    late = db_client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=auth(seed.TEACHER),
                          json=dict(version=row["version"], action="create_followup"))
    assert late.status_code == 409, late.text
    with seeded_db.begin() as conn, pytest.raises(ApiError) as gone:
        key = conn.scalar(text("SELECT dispatch_id FROM agent_reviews WHERE id=:id"), dict(id=row["id"]))
        commands.create_followup(conn, ORG, key, seed.TEACHER)
    assert gone.value.status == 409
    reader = add(seeded_db, rid, THANKS)  # 닫힌 부탁은 다시 묻지도, 다시 만들지도 않는다
    assert mine not in left(db_client) and mine not in [row["quote"] for row in reader.shown or ()]


@pytest.mark.parametrize("name", ["question-and-meeting", "meeting-under-question", "complaint-and-meeting"])
@pytest.mark.parametrize("divided", [True, False], ids=["new-meeting", "no-new-meeting"])
def test_a_changed_ask_is_closed_only_when_the_new_one_is_there(seeded_db, db_client, name, divided):
    rid = ask(seeded_db, SHAPES[name])
    add(seeded_db, rid, MOVED, changed=[1], marks={} if divided else {MOVED: dict(work_type="inquiry")})
    assert left(db_client) == [MOVED if divided else MEET]
    assert closed(seeded_db, rid) == (["changed"] if divided else [])


def test_nothing_is_closed_by_a_version_that_was_passed(seeded_db, db_client):
    """거뒀다고 읽는 사이 새 글이 또 오면 저장하지 않는다. 다음 판이 다시 읽는다."""
    rid = ask(seeded_db, SHAPES["question-and-meeting"])
    say(seeded_db, rid, OVER)
    run_all(seeded_db, rid, Reader(OVER, withdrawn=[1], meanwhile=lambda: say(seeded_db, rid, THANKS)))
    assert left(db_client) == [MEET] and not closed(seeded_db, rid)
    reader = Reader(OVER, THANKS)
    run_all(seeded_db, rid, reader)
    assert [row["quote"] for row in reader.shown] == [MEET, LUNCH]


@every_shape
def test_an_ask_the_teacher_settled_does_not_come_back(seeded_db, db_client, shape):
    rid = ask(seeded_db, shape)
    row, = asks(db_client)
    done = db_client.post(f"{BASE}/staff/reviews/{row['id']}/decisions", headers=auth(seed.TEACHER),
                          json=dict(version=row["version"], action="confirm"))
    assert done.status_code == 200, done.text
    reader = add(seeded_db, rid, THANKS, *(shape[1] if shape[0] == "consultation" else ()), THANKS)
    assert shape[2] not in [row["quote"] for row in reader.shown or ()] and shape[2] not in left(db_client)


@pytest.mark.parametrize("name", ["question-and-meeting", "question-under-meeting"])
def test_the_new_homeroom_teacher_goes_on(seeded_db, db_client, name):
    rid, mine = ask(seeded_db, SHAPES[name]), SHAPES[name][2]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET user_id=:new WHERE user_id=:old AND classroom_id=:room"),
                     dict(new=seed.TEACHER_AIDE, old=seed.TEACHER, room=seed.CLASS_STAR))
    add(seeded_db, rid, THANKS)
    assert not asks(db_client) and left(db_client, seed.TEACHER_AIDE) == [mine]
    assert bodies(seeded_db, go_on(db_client, asks(db_client, seed.TEACHER_AIDE)[0], seed.TEACHER_AIDE)) == [mine]


def test_an_unclear_risk_does_not_lock_the_ask(seeded_db, db_client):
    """섞인 상담의 위험은 답장 카드에서 먼저 정한다. 새 글이 와 그 카드가 물러나면 이어 간 접수에서 다시 가린다."""
    rid = ask(seeded_db, SHAPES["question-and-meeting"], marks={MEET: dict(risk_level="uncertain")})
    assert not asks(db_client)
    reader = add(seeded_db, rid, OVER, withdrawn=[1])
    assert [row["quote"] for row in reader.shown] == [LUNCH] and left(db_client).count(MEET) == 1  # 위험을 정하지 않은 부탁은 새 글로 닫지 않는다
    second = go_on(db_client, next(row for row in asks(db_client) if row["request_preview"] == MEET))
    assert bodies(seeded_db, second) == [MEET] and MEET not in left(db_client)


@pytest.mark.parametrize("later", ["[TEST] 화요일은 괜찮아요.", "[TEST] 금요일 오전 열 시로요."])
def test_changed_consultation_reads_and_moves_both_fragments_once(seeded_db, db_client, later):
    from tests.integration.db.test_continued_consult import drain
    earlier = "[TEST] 토요일 말고 평일 5시요."
    rid = ask(seeded_db, ("inquiry", (earlier,), earlier))
    say(seeded_db, rid, later)
    seen = []
    class TimeReader(Reader):
        def json(self, system, user):
            data = json.loads(user)
            if "text" in data:
                seen.append(data["text"])
                return dict(weekdays=[1], after="17:00")
            return super().json(system, user)
    drain(seeded_db, rid, TimeReader(later, changed=[1], marks={later: dict(slot_quote=later)}))
    row, = asks(db_client)
    expected = f"{earlier}\n{later}"
    assert seen and all(t == expected for t in seen)
    with seeded_db.connect() as conn:
        flags = conn.scalar(text("SELECT detail->'flags' FROM events WHERE request_id=:r AND detail->>'dispatch_id'=(SELECT dispatch_id::text FROM agent_reviews WHERE id=:d) AND detail ? 'flags'"), dict(r=rid, d=row["id"]))
    assert len(flags["consultation_spans"]) == 2
    assert closed(seeded_db, rid) == ["changed"]
    next_rid = go_on(db_client, row)
    assert bodies(seeded_db, next_rid) == [expected]
    add(seeded_db, rid, THANKS)
    assert closed(seeded_db, rid) == ["changed"] and not asks(db_client)
