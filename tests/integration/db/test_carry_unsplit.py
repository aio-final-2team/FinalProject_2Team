"""[TEST] 답을 기다리며 이어 쓴 글: 앞 판에서 나눈 질문은 그 분류 그대로 남고, 감독 AI는 아직 나누지 않은 글만 나눠요."""

import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.requests import commands
from app.modules.requests.requests import sweep_expired_requests
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import QUOTE, model, run_all, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_reply_carry import (CARE, ORG, SHOES, THANKS, VACATION, _half_answered, _open_cards, _send, _span,
                                                   _spy, _write)

LUNCH, MEET, PILL = "[TEST] 도시락도 싸나요?", "다음 주에 상담도 하고 싶어요", "[TEST] 오늘 해열제 먹었나요?"
DOSE, RIDE = "[TEST] 오늘 2시에 해열제 5ml 먹여 주세요.", "4시에 이모가 데리러 가요."
JOBS = {MEET: "consultation", DOSE: "medication", RIDE: "pickup"}
MARKS = {THANKS: dict(intent="notice"), PILL: dict(child_info="medication"), RIDE: dict(pickup_relation="이모", pickup_time="4시"),
         DOSE: dict(medication_name="해열제", medication_dose="5ml", medication_time="2시")}


class Reader:
    """감독 AI 대역. 받은 글(open_text가 있으면 그것만)에 든 아는 문장을 모두 순서대로 나눠요."""

    def __init__(self, *more):
        self.known, self.read = [VACATION, CARE.strip(), SHOES, LUNCH, MEET, PILL, DOSE, RIDE, THANKS, *more], []

    def json(self, system, user):
        data = json.loads(user)
        body = data.get("open_text", data["body"])
        self.read.append(body)
        base = dict(risk_level="normal", topic_key="other", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None)
        items = [{**base, "work_type": JOBS.get(quote, "inquiry"), "quote": quote, **MARKS.get(quote, {})}
                 for quote in sorted((q for q in self.known if q in body), key=body.index)]
        private = next((item["child_info"] for item in items if item["child_info"]), None)
        asks = any(item["intent"] == "ask" for item in items)
        return dict(base, child_info=private, intent="ask" if asks else "notice", items=items)


class Literal(Reader):
    """지시문을 글자 그대로 따르는 대역. '마지막 보호자 글'을 나누라고 하면 앞 글이 남아 있어도 마지막 글만 나눠요."""

    def json(self, system, user):
        data = json.loads(user)
        if "마지막 보호자 글의 업무마다" in system:
            data["open_text"] = data.get("open_text", data["body"]).rsplit("\n", 1)[-1]
        return super().json(system, json.dumps(data, ensure_ascii=False))


def _start(engine, body, kind="inquiry", **more):
    with engine.begin() as conn:
        return commands.intake(conn, users.get_user(seed.PARENT), type=kind, child_id=seed.CHILD, body=body,
                               client_request_id=str(uuid4()), trace_id="[TEST]", design="a", **more)[0]["id"]


def _post(client, rid, body):
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": body}).status_code == 201


def _run(engine, rid, reader=None):
    """밀린 판을 차례로 모두 돌려요. 새 글이 온 판은 건너뛰어요."""
    reader = reader or Reader()
    while True:
        with engine.connect() as conn:
            if not any(row["seq"] is None and row["status"] == "open" for row in dispatches(conn, rid)):
                return reader
        run_all(engine, rid, reader)


def _held(engine, rid, question):
    """이 질문의 원문을 맡은 열린 답장 카드들이에요."""
    with engine.connect() as conn:
        said = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
    at = said.index(question)
    return [c for c in _open_cards(engine, rid) if c["evidence_start"] <= at and at + len(question) <= c["evidence_end"]]


AFTER = {"question": (LUNCH,), "thanks": (THANKS,), "question-meet": (LUNCH, MEET), "meet-question": (MEET, LUNCH), "meet": (MEET,)}


@pytest.mark.parametrize("last", AFTER.values(), ids=AFTER)
@pytest.mark.parametrize("answered", [False, True], ids=["no-answer", "half-answered"])
def test_waiting_question_keeps_its_own_card(db_client, seeded_db, monkeypatch, answered, last):
    """답을 기다리는 질문 뒤에 무엇을 이어 써도, 그 질문은 자기 카드에 남고 새 질문은 따로 카드가 생겨요."""
    model(monkeypatch, _write)
    if answered:
        rid, _ = _half_answered(db_client, seeded_db)
        _post(db_client, rid, SHOES)
    else:
        rid = _start(seeded_db, SHOES)
    _run(seeded_db, rid)
    first, = _held(seeded_db, rid, SHOES)
    _post(db_client, rid, " ".join(last))
    reader = _run(seeded_db, rid)
    assert reader.read == [" ".join(last)]  # 이미 나눈 앞 글은 다시 나누지 않아요
    waiting = [SHOES, *([CARE.strip()] if answered else []), *([LUNCH] if LUNCH in last else [])]
    assert [len(_held(seeded_db, rid, question)) for question in waiting] == [1] * len(waiting)
    assert len(_open_cards(seeded_db, rid)) == len(waiting)  # 상담 부탁·감사 인사에 빈 답장 카드를 더 만들지 않아요
    assert _span(_held(seeded_db, rid, SHOES)[0]) == _span(first)


@pytest.mark.parametrize("answered", [False, True], ids=["no-answer", "half-answered"])
@pytest.mark.parametrize("asked", [(PILL,), (SHOES, PILL)], ids=["pill", "question-pill"])
@pytest.mark.parametrize("carded", [True, False], ids=["after-card", "before-card"])
@pytest.mark.parametrize("reader", [Reader, Literal], ids=["splits-all", "literal"])
def test_sensitive_question_never_reaches_the_answer_ai(db_client, seeded_db, monkeypatch, answered, asked, carded, reader):
    """투약을 물은 뒤 보통 질문을 이어 써도, 투약 질문은 민감한 질문으로 남아 답을 쓰고 검사하는 AI에 가지 않아요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    if answered:
        rid, _ = _half_answered(db_client, seeded_db)
        _post(db_client, rid, " ".join(asked))
    else:
        rid = _start(seeded_db, " ".join(asked))
    seen = _spy(monkeypatch)
    if carded:
        _run(seeded_db, rid, reader())
    _post(db_client, rid, LUNCH)
    _run(seeded_db, rid, reader())
    assert [len(_held(seeded_db, rid, question)) for question in (*asked, LUNCH)] == [1] * (len(asked) + 1)
    assert any("도시락도" in text_ for text_ in seen) and not any("해열제 먹었" in text_ for text_ in seen)


def test_message_the_planner_skipped_is_treated_as_sensitive(db_client, seeded_db, monkeypatch):
    """나눌 글이 둘인데 감독 AI가 앞 글을 건너뛰면, 뒤 글의 분류로 답하지 않고 AI에 보내지 않아요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid = _start(seeded_db, PILL)
    _post(db_client, rid, LUNCH)
    seen, reader = _spy(monkeypatch), Reader()
    reader.known = [LUNCH]
    _run(seeded_db, rid, reader)
    assert len(_held(seeded_db, rid, PILL)) == 1 and not any("해열제 먹었" in text_ for text_ in seen)


def _requests(engine, kind):
    with engine.connect() as conn:
        return conn.scalars(text("""SELECT m.body FROM requests r JOIN request_messages m ON m.request_id=r.id
            WHERE r.type=:kind AND m.body=ANY(:bodies)"""), dict(kind=kind, bodies=[DOSE, RIDE])).all()


def test_care_and_meeting_in_a_second_message_become_requests(db_client, seeded_db, monkeypatch):
    """카드가 생기기 전에 질문과 부탁을 두 글로 나눠 써도, 부탁은 자기 글만 옮긴 요청이 돼요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, LUNCH)
    _post(db_client, rid, DOSE)
    _run(seeded_db, rid)
    assert _requests(seeded_db, "medication") == [DOSE] and len(_held(seeded_db, rid, LUNCH)) == 1

    rid = _start(seeded_db, SHOES)
    _post(db_client, rid, MEET)
    _run(seeded_db, rid)
    assert len(_held(seeded_db, rid, SHOES)) == 1
    with seeded_db.begin() as conn:
        item = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND work_type='consultation'"), dict(rid=rid))
        made = commands.create_followup(conn, ORG, item, seed.TEACHER)
        assert [m["body"] for m in commands.messages(conn, ORG, made)] == [MEET]


@pytest.mark.parametrize("kind", ["inquiry", "medication"])
def test_care_already_made_is_not_made_again(db_client, seeded_db, monkeypatch, kind):
    """답장 카드 없이 오늘 케어에만 올린 글도 이미 나눈 글이에요. 이어 써도 같은 귀가 요청이 또 생기지 않아요."""
    model(monkeypatch, _write)
    first, more = (THANKS, {}) if kind == "inquiry" else (
        DOSE, dict(medication_name="해열제", medication_dose="5ml", medication_time="14:00"))
    rid = _start(seeded_db, f"{first} {RIDE}", kind, **more)
    _run(seeded_db, rid)
    assert not _open_cards(seeded_db, rid) and _requests(seeded_db, "pickup") == [RIDE]
    _post(db_client, rid, LUNCH)
    reader = _run(seeded_db, rid)
    assert set(reader.read) == {LUNCH} and _requests(seeded_db, "pickup") == [RIDE]


@pytest.mark.parametrize("started", [False, True], ids=["skipped", "stopped"])
def test_version_without_a_review_is_still_unsplit(db_client, seeded_db, monkeypatch, started):
    """시작 전에 새 글이 와서 건너뛴 판도, 항목만 등록하고 멈춘 판도 아직 나누지 않은 글로 남아요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, VACATION)
    if started:  # 초안을 쓰는 사이 새 글이 와요
        upload(f"[TEST] 방학 안내 {QUOTE}")
        write, sent = reply._Model.json, []

        def write_late(self, system, user):
            if not sent:
                sent.append(_post(db_client, rid, LUNCH))
            return write(self, system, user)
        monkeypatch.setattr(reply._Model, "json", write_late)
        run_all(seeded_db, rid, Reader())
        assert sent and not _open_cards(seeded_db, rid)
    else:
        _post(db_client, rid, LUNCH)
    reader = _run(seeded_db, rid)
    assert reader.read[-1] == f"{VACATION}\n{LUNCH}"
    assert [len(_held(seeded_db, rid, question)) for question in (VACATION, LUNCH)] == [1, 1]


def test_waiting_question_survives_in_a_long_talk(db_client, seeded_db, monkeypatch):
    """대화가 길어 AI에 뒷부분만 보내도, 앞에서 답을 못 받은 질문의 카드는 남아요."""
    model(monkeypatch, _write)
    rid, care = _half_answered(db_client, seeded_db)
    long = "[TEST] " + "가" * 1900
    for last in (f"{long} 끝", f"{long} 둘", f"{long} 셋"):
        _post(db_client, rid, last)
        _run(seeded_db, rid, Reader(last))
    _post(db_client, rid, LUNCH)
    _run(seeded_db, rid)
    assert [_span(c) for c in _held(seeded_db, rid, CARE.strip())] == [_span(care)]
    assert len(_held(seeded_db, rid, LUNCH)) == 1


@pytest.mark.parametrize("early", [False, True], ids=["after-new-card", "before-new-card"])
def test_held_question_moves_to_the_new_card(db_client, seeded_db, monkeypatch, early):
    """보류한 질문 뒤에 이어 쓰면 그 질문은 새 카드로 이어지고, 보류가 풀리는 날 옛 카드만 닫혀요. 새 카드보다 먼저 풀려도 같아요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, SHOES)
    _run(seeded_db, rid)
    old, = _open_cards(seeded_db, rid)
    until = datetime.now(KST).date() + timedelta(days=2)
    assert decide(db_client, old["id"], "hold", old["version"], reason_text="[TEST] 확인 중", hold_until=str(until)).status_code == 200
    _post(db_client, rid, THANKS)
    if not early:
        _run(seeded_db, rid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=old["id"]))
    sweep_expired_requests()
    if early:
        _run(seeded_db, rid)
    new, = _held(seeded_db, rid, SHOES)
    assert new["id"] != old["id"] and _span(new) == _span(old)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM cards WHERE id=:id"), dict(id=old["id"])) == "rejected"
    new, = _open_cards(seeded_db, rid)
    assert _send(db_client, new, "[TEST] 네, 챙겨 주세요.") == "sent_or_booked"
