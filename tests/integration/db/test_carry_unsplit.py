"""[TEST] 답을 기다리며 이어 쓴 글: 앞 판에서 나눈 질문은 그 분류 그대로 남고, 감독 AI는 아직 나누지 않은 글만 나눠요."""

import json
from datetime import datetime, timedelta
from threading import Lock
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST, next_school_day
from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.orchestration import entry
from app.modules.requests import commands
from app.modules.requests.requests import sweep_expired_requests
from tests.fake_supervisor import preference_response
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import QUOTE, model, run_all, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_reply_carry import (CARE, INSTRUCTION, ORG, SHOES, THANKS, VACATION, _detail, _half_answered, _instructed,
                                                   _open_cards, _reports, _send, _span, _spy, _write)

LUNCH, MEET, PILL = "[TEST] 도시락도 싸나요?", "다음 주에 상담도 하고 싶어요", "[TEST] 오늘 해열제 먹었나요?"
DOSE, RIDE = "[TEST] 오늘 2시에 해열제 5ml 먹여 주세요.", "4시에 이모가 데리러 가요."
WHEN, BAD_DAY = "화요일 오후 2시가 좋겠어요.", "[TEST] 2월 30일에 상담하고 싶어요"
OTHERS, UNSURE = "[TEST] 친구 엄마 번호 알려 주세요.", "[TEST] 아이가 자꾸 원에 안 가려고 해요."
JOBS = {MEET: "consultation", WHEN: "consultation", BAD_DAY: "consultation", DOSE: "medication", RIDE: "pickup"}
MARKS = {WHEN: dict(continues=True), THANKS: dict(intent="notice"), OTHERS: dict(out_of_scope_kind="others_privacy"), UNSURE: dict(risk_level="uncertain"),
         PILL: dict(child_info="medication"), RIDE: dict(pickup_relation="이모", pickup_time="4시"),
         DOSE: dict(medication_name="해열제", medication_dose="5ml", medication_time="2시")}


def consultation_answers():
    """분류와 별개의 희망 모델 정답. 정해 둔 합성 상담 구절에만 답해요."""
    today = datetime.now(KST).date()
    monday = today + timedelta(days=7 - today.weekday())
    week = dict(date_from=str(monday), date_to=str(monday + timedelta(days=6)))
    clock = dict(weekdays=[1], after="14:00", before="14:30")
    return {MEET: week, WHEN: clock, BAD_DAY: {"unclear": True},
            f"{BAD_DAY} {WHEN}": clock,
            "\n".join([WHEN, WHEN]): clock,
            **{separator.join([MEET, WHEN]): dict(week, **clock) for separator in (" ", "\n")}}


class Reader:
    """감독 AI 대역. 받은 글(open_text가 있으면 그것만)에 든 아는 문장을 모두 순서대로 나눠요."""

    def __init__(self, *more, wishes=None):
        self.known, self.read = [VACATION, CARE.strip(), SHOES, LUNCH, MEET, WHEN, BAD_DAY, PILL, DOSE, RIDE, THANKS, OTHERS, UNSURE,
                                *more], []
        self.wishes, self.wish_reads = consultation_answers(), []
        self.wishes.update(wishes or {})

    def json(self, system, user):
        data = json.loads(user)
        if "text" in data:
            return preference_response(data, self.wishes, self.wish_reads)
        body = data.get("open_text", data["body"])
        self.read.append(body)
        base = dict(risk_level="normal", topic_key="other", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None)
        items = [{**base, "work_type": JOBS.get(quote, "inquiry"), "quote": quote, **MARKS.get(quote, {})}
                 for quote in sorted((q for q in self.known if q in body), key=body.index)]
        private = next((item["child_info"] for item in items if item["child_info"]), None)
        asks = any(item["intent"] == "ask" for item in items)
        base["risk_level"] = next((item["risk_level"] for item in items if item["risk_level"] != "normal"), "normal")
        if len(items) == 1:
            base["out_of_scope_kind"] = items[0]["out_of_scope_kind"]
        return dict(base, child_info=private, intent="ask" if asks else "notice", items=items)


class Literal(Reader):
    """지시문을 글자 그대로 따르는 대역. '마지막 보호자 글'을 나누라고 하면 앞 글이 남아 있어도 마지막 글만 나눠요."""

    def json(self, system, user):
        data = json.loads(user)
        if "text" in data:
            return super().json(system, user)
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


def _pushed_out(monkeypatch, client, engine, rid, job, new=LUNCH):
    """나눈 판에서 이 업무만 새 글에 밀리게 해요. 다른 항목이 다 끝난 뒤에 새 글이 와요."""
    run, sent = entry._Run.execute, []

    def execute(self, row):
        if row["seq"] is not None and row["work_type"] == job and not sent:
            until = monotonic() + 20
            while monotonic() < until:
                with engine.connect() as conn:
                    if not any(r["seq"] is not None and r["id"] != row["id"] and r["status"] == "open" for r in dispatches(conn, rid)):
                        break
                sleep(0.05)
            sent.append(_post(client, rid, new))
        return run(self, row)
    monkeypatch.setattr(entry._Run, "execute", execute)


@pytest.mark.parametrize("job", ["inquiry", "consultation", "pickup"])
def test_item_pushed_out_by_a_new_message_is_carried(db_client, seeded_db, monkeypatch, job):
    """한 글을 나눠 일부는 끝나고 하나는 새 글에 밀렸으면, 밀린 일도 새 판에서 이어서 해요. 끝난 귀가 요청은 또 만들지 않아요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, f"{SHOES} {MEET} {RIDE}")
    _pushed_out(monkeypatch, db_client, seeded_db, rid, job)
    reader = _run(seeded_db, rid)
    assert reader.read[-1] == LUNCH and _requests(seeded_db, "pickup") == [RIDE]
    assert [len(_held(seeded_db, rid, question)) for question in (SHOES, LUNCH)] == [1, 1]
    with seeded_db.begin() as conn:
        rows = conn.execute(text("""SELECT d.id,d.input_version FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.incident_id=:rid AND d.work_type='consultation' AND r.kind<>'director_report'"""), dict(rid=rid)).all()
        assert len(rows) == 1  # 상담 확인 항목은 한 번만 남아요
        if job == "consultation":
            made = commands.create_followup(conn, ORG, rows[0].id, seed.TEACHER)
            assert [m["body"] for m in commands.messages(conn, ORG, made)] == [MEET]


@pytest.mark.parametrize("job", ["consultation", "pickup"])
def test_job_pushed_out_by_an_urgent_message_is_not_lost(db_client, seeded_db, monkeypatch, job):
    """새 글이 긴급이어서 글 전체를 원장님께 올려도, 앞 글에서 못 끝낸 귀가·상담 부탁은 담임에게 남아요."""
    model(monkeypatch, _write)
    rid, hurt = _start(seeded_db, f"{SHOES} {MEET} {RIDE}"), "[TEST] 아이가 머리를 다쳐서 피가 나요"
    _pushed_out(monkeypatch, db_client, seeded_db, rid, job, hurt)
    _run(seeded_db, rid, Reader(hurt))
    assert _reports(seeded_db, rid) == 1 and _requests(seeded_db, "pickup") == [RIDE]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""SELECT count(*) FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.incident_id=:rid AND d.work_type='consultation' AND r.kind<>'director_report'"""), dict(rid=rid)) == 1


def test_everything_pushed_out_is_split_again(db_client, seeded_db, monkeypatch):
    """나누기만 하고 아무 일도 못 끝낸 판은 다시 나눠요. 귀가 요청은 한 번 생기고 질문도 남아요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, f"{SHOES} {RIDE}")
    run, sent, lock = entry.run_dispatch, [], Lock()

    def late(key, *args, **more):
        with lock:
            if "inputs" in more and not sent:
                sent.append(_post(db_client, rid, LUNCH))
        return run(key, *args, **more)
    monkeypatch.setattr(entry, "run_dispatch", late)
    reader = _run(seeded_db, rid)
    assert sent and reader.read[-1] == f"{SHOES} {RIDE}\n{LUNCH}" and _requests(seeded_db, "pickup") == [RIDE]
    assert [len(_held(seeded_db, rid, question)) for question in (SHOES, LUNCH)] == [1, 1]


def test_pickup_is_made_once_when_a_message_comes_right_after(db_client, seeded_db, monkeypatch):
    """귀가 요청을 만들자마자 새 글이 와서 검토 기록을 못 남겨도, 같은 귀가 요청이 또 생기지 않아요."""
    model(monkeypatch, _write)
    rid, sent = _start(seeded_db, f"{THANKS} {RIDE}"), []
    monkeypatch.setattr(entry, "run_care_soon", lambda _: sent or sent.append(_post(db_client, rid, LUNCH)))
    _run(seeded_db, rid)
    assert sent and _requests(seeded_db, "pickup") == [RIDE] and len(_held(seeded_db, rid, LUNCH)) == 1


@pytest.mark.parametrize("answered", [True, False])
def test_message_after_thanks_is_read_alone(db_client, seeded_db, monkeypatch, answered):
    """감사 인사는 카드가 없어도 이미 읽은 글이에요. 그 뒤 질문만 나누고, 인사를 건너뛰었다고 민감한 질문으로 보지 않아요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid = _start(seeded_db, SHOES)
    _run(seeded_db, rid)
    if answered:
        _send(db_client, _open_cards(seeded_db, rid)[0], "[TEST] 네, 챙겨 주세요.")
    _post(db_client, rid, THANKS)
    _run(seeded_db, rid)
    _post(db_client, rid, LUNCH)
    seen, reader = _spy(monkeypatch), Reader()
    reader.known = [LUNCH]
    _run(seeded_db, rid, reader)
    assert reader.read == [LUNCH] and len(_held(seeded_db, rid, SHOES)) == (0 if answered else 1)
    assert any("도시락도" in text_ for text_ in seen)


@pytest.mark.parametrize("question,code", [(OTHERS, "H7"), (UNSURE, "H6")], ids=["out-of-scope", "uncertain"])
def test_question_pushed_out_before_its_report_keeps_its_risk(db_client, seeded_db, monkeypatch, question, code):
    """원장님께 올리기 전에 새 글에 밀린 질문은 원래 분류 그대로 이어져 이번에 올라가요. 보통 질문이 되지 않아요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid = _start(seeded_db, f"{question} {RIDE}")
    _pushed_out(monkeypatch, db_client, seeded_db, rid, "inquiry")
    _run(seeded_db, rid)
    with seeded_db.connect() as conn:
        held = conn.execute(text("""SELECT h.code,d.evidence_start FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:rid AND d.input_version=(SELECT max(input_version) FROM agent_dispatch WHERE incident_id=:rid)"""),
                            dict(rid=rid)).all()
        risk = conn.scalar(text("SELECT risk_level FROM requests WHERE id=:rid"), dict(rid=rid))
    assert risk == ("uncertain" if code == "H6" else "normal")
    assert (code, 0) in [tuple(row) for row in held] and _reports(seeded_db, rid) == (code == "H7")  # 판단 필요는 선생님 카드로 와요
    assert _requests(seeded_db, "pickup") == [RIDE] and len(_held(seeded_db, rid, LUNCH)) == 1
    if code == "H6":  # 재분류하기 전에는 어느 카드도 보낼 수 없어요
        for card in _open_cards(seeded_db, rid):
            sent = decide(db_client, card["id"], "edit_approve", card["version"], edited_content={"text": "[TEST] 네."})
            assert sent.status_code == 409


def test_instructed_question_pushed_out_is_not_reported_again(db_client, seeded_db, monkeypatch):
    """원장님이 지시해 카드가 열린 질문은, 이어 받은 판에서 새 글에 밀려도 다시 보고하지 않고 직접 쓰는 카드로 남아요."""
    model(monkeypatch, _write)
    rid, others = _instructed(db_client, seeded_db)
    _post(db_client, rid, RIDE)
    _pushed_out(monkeypatch, db_client, seeded_db, rid, "inquiry")
    _run(seeded_db, rid)
    card, = [c for c in _open_cards(seeded_db, rid) if _span(c) == _span(others)]
    detail = _detail(db_client, card["id"])
    assert _reports(seeded_db, rid) == 1 and detail["director_instruction"]["text"] == INSTRUCTION
    assert not detail["card"]["draft"].get("text") and _requests(seeded_db, "pickup") == [RIDE]


def test_meeting_told_over_two_messages_becomes_one_request(db_client, seeded_db, monkeypatch):
    """상담 부탁과 희망 시간을 두 글로 나눠 써도, 상담 요청 하나에 두 글이 다 담겨요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, f"{SHOES} {MEET}")
    _post(db_client, rid, WHEN)
    _run(seeded_db, rid)
    with seeded_db.begin() as conn:
        item, = conn.scalars(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND work_type='consultation'"), dict(rid=rid))
        made = commands.create_followup(conn, ORG, item, seed.TEACHER)
        assert [m["body"] for m in commands.messages(conn, ORG, made)] == [f"{MEET}\n{WHEN}"]


def test_held_meeting_card_closes_when_the_parent_writes_again(db_client, seeded_db, monkeypatch):
    """보류한 상담 답장 카드는 보호자가 새 날짜를 보내면 다시 열리지 않아요. 새 글로 정한 카드만 남아요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, BAD_DAY, "consultation")
    _run(seeded_db, rid)
    old, = _open_cards(seeded_db, rid)
    until = datetime.now(KST).date() + timedelta(days=2)
    assert decide(db_client, old["id"], "hold", old["version"], reason_text="[TEST] 확인 중", hold_until=str(until)).status_code == 200
    _post(db_client, rid, WHEN)
    _run(seeded_db, rid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=old["id"]))
    sweep_expired_requests()
    with seeded_db.connect() as conn:
        status = dict(conn.execute(text("SELECT id,status FROM cards WHERE request_id=:rid"), dict(rid=rid)).all())
    assert status.pop(old["id"]) == "rejected" and len(status) == 1 and "pending" in status.values()


# 날짜를 글자로 박으면 그날 상담 시간이 끝난 저녁부터 시험이 깨져서, 늘 다다음 등원일로 물어요.
AHEAD = next_school_day(next_school_day(datetime.now(KST).date()))


@pytest.mark.parametrize("kind", ["inquiry", "consultation"])
@pytest.mark.parametrize("care,when", [(DOSE, f"{AHEAD.month}월 {AHEAD.day}일에 가능해요."), (RIDE, "화요일에 가능해요.")], ids=["dose", "ride"])
def test_meeting_does_not_swallow_finished_care_between(db_client, seeded_db, monkeypatch, kind, care, when):
    """상담 부탁과 새 희망 날짜 사이에 이미 오늘 케어에 올린 투약·귀가가 있으면 합치지 않아요. 약 이야기가 상담 희망을 읽는 AI로 가지 않아요."""
    from app.modules.consultations import slots

    model(monkeypatch, _write)
    ask = "상담하고 싶어요."
    monkeypatch.setitem(JOBS, ask, "consultation")
    monkeypatch.setitem(JOBS, when, "consultation")
    read, fallback = [], slots.fallback_preference
    monkeypatch.setattr(slots, "fallback_preference", lambda body, now: read.append(body) or fallback(body, now))
    rid = _start(seeded_db, f"{SHOES} {ask} {care}", kind)
    _pushed_out(monkeypatch, db_client, seeded_db, rid, "consultation", when)
    wanted = dict(date_from=str(AHEAD), date_to=str(AHEAD)) if care == DOSE else dict(weekdays=[1])
    _run(seeded_db, rid, Reader(ask, when, wishes={ask: {}, when: wanted}))
    with seeded_db.connect() as conn:
        spans = conn.execute(text("""SELECT d.evidence_start,d.evidence_end FROM agent_dispatch d WHERE d.incident_id=:rid
            AND d.work_type='consultation' AND d.input_version=(SELECT max(input_version) FROM agent_dispatch WHERE incident_id=:rid)
            AND d.seq IS NOT NULL ORDER BY 1"""), dict(rid=rid)).all()
        said = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
        slots_sent = conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid AND kind='consult_slots' AND status<>'rejected'"),
                                 dict(rid=rid))
    assert slots_sent == (kind == "consultation")  # 보호자에게 가는 시간 고르기 카드는 한 장이에요
    assert _requests(seeded_db, JOBS[care]) == [care]
    if kind == "inquiry":  # 상담 요청도 다시 나눈 상담 조각만 희망에 사용해요
        assert [said[a:b].strip() for a, b in spans][-1] == when and not any(care in said[a:b] for a, b in spans)
    assert when in read and not any(care in body and when in body for body in read)


def test_urgent_message_makes_one_report_and_keeps_the_held_card_closed(db_client, seeded_db, monkeypatch):
    """긴급 글에 질문이 둘 있어도 원장님 보고는 글 전체로 한 장이고, 밀린 귀가는 담임에게 남아요. 보류한 옛 카드는 다시 열리지 않아요."""
    model(monkeypatch, _write)
    hurt = "[TEST] 아이가 머리를 다쳐서 피가 나요!"
    rid = _start(seeded_db, SHOES)
    _run(seeded_db, rid)
    old, = _open_cards(seeded_db, rid)
    until = datetime.now(KST).date() + timedelta(days=2)
    assert decide(db_client, old["id"], "hold", old["version"], reason_text="[TEST] 확인 중", hold_until=str(until)).status_code == 200
    _post(db_client, rid, f"{THANKS} {RIDE}")
    _pushed_out(monkeypatch, db_client, seeded_db, rid, "pickup", f"{hurt} {LUNCH}")
    _run(seeded_db, rid, Reader(hurt))
    assert _reports(seeded_db, rid) == 1 and _requests(seeded_db, "pickup") == [RIDE]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE cards SET hold_until=CURRENT_DATE WHERE id=:id"), dict(id=old["id"]))
    sweep_expired_requests()
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM cards WHERE id=:id"), dict(id=old["id"])) == "rejected"
        assert conn.scalar(text("SELECT urgency FROM requests WHERE id=:rid"), dict(rid=rid)) == "urgent"


def _live(engine, rid, kind="director_report"):
    """아직 닫히지 않은 카드가 맡은 원문들이에요."""
    with engine.connect() as conn:
        said = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
        rows = conn.execute(text("""SELECT d.evidence_start,d.evidence_end FROM cards c JOIN agent_reviews r ON r.card_id=c.id
            JOIN agent_dispatch d ON d.id=r.dispatch_id WHERE c.request_id=:rid AND c.kind=:kind
            AND c.status IN ('pending','in_review','unassigned') ORDER BY c.id"""), dict(rid=rid, kind=kind)).all()
    return [said[a:b] for a, b in rows]


@pytest.mark.parametrize("new", [LUNCH, THANKS], ids=["question", "thanks"])
def test_report_the_director_never_saw_comes_back(db_client, seeded_db, monkeypatch, new):
    """원장님이 정하기 전에 새 글에 밀려 닫힌 보고는 새 판에서 다시 올라와요. 한 번 더 써도 한 장이고, AI가 답을 쓰지 않아요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid = _start(seeded_db, OTHERS)
    _run(seeded_db, rid)
    seen = _spy(monkeypatch)
    for body in (new, SHOES):
        _post(db_client, rid, body)
        _run(seeded_db, rid)
        assert _live(seeded_db, rid) == [OTHERS]
    assert len(_held(seeded_db, rid, SHOES)) == 1 and len(_open_cards(seeded_db, rid)) == 1 + (new == LUNCH)
    assert not any("친구 엄마" in text_ for text_ in seen)


def test_uncertain_private_report_opens_a_reply_when_the_director_says_normal(db_client, seeded_db, monkeypatch):
    """다른 가정 이야기 같다고 답장 없이 원장에게만 올린 글을 원장이 보통으로 정하면, 담임이 직접 쓸 카드와 알림이 생겨요."""
    model(monkeypatch, _write)
    monkeypatch.setitem(MARKS, OTHERS, dict(risk_level="uncertain", out_of_scope_kind="others_privacy",
                                             boundary=dict(scope_kind="others_privacy", independent=True, subject_child_id=None)))
    rid = _start(seeded_db, OTHERS)
    _run(seeded_db, rid)
    assert _holds(seeded_db, rid) == ["H6"] and not _open_cards(seeded_db, rid)
    with seeded_db.connect() as conn:
        report = conn.scalar(text("SELECT id FROM cards WHERE request_id=:rid AND kind='director_report'"), dict(rid=rid))
    said = db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR), json=dict(version=1, instruction=INSTRUCTION))
    assert said.status_code == 409 and "급한 글인지" in said.json()["error"]["message"]
    done = db_client.post(f"{BASE}/cards/{report}/reclassify", headers=auth(seed.DIRECTOR),
                          json=dict(version=1, risk_level="normal", reason="[TEST] 우리 아이 이야기예요"))
    assert done.status_code == 200 and done.json()["request"]["status"] == "awaiting_review", done.text
    card, = _open_cards(seeded_db, rid)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE card_id=:id AND recipient_id=:who"),
                           dict(id=card["id"], who=seed.TEACHER)) == 1
    assert _send(db_client, card, "[TEST] 네, 확인해서 알려 드릴게요.") == "sent_or_booked"


def test_note_on_a_report_is_not_the_directors_decision(db_client, seeded_db, monkeypatch):
    """보고가 '원장 확인 중'이 아닐 때 원장이 말만 남기면, 그 보고가 새 글에 밀려도 끝난 것으로 보지 않고 다시 올려요."""
    upload(f"[TEST] 도시락 안내 {QUOTE}")
    model(monkeypatch, _write)
    rid = _start(seeded_db, OTHERS)
    _run(seeded_db, rid)
    with seeded_db.begin() as conn:
        report, version = conn.execute(text("""UPDATE requests SET status='awaiting_review' WHERE id=:rid
            RETURNING (SELECT id FROM cards WHERE request_id=:rid AND kind='director_report'), 1"""), dict(rid=rid)).one()
    held, seen = _holds(seeded_db, rid), _spy(monkeypatch)
    said = db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=version, instruction=INSTRUCTION))
    assert said.status_code == 200 and said.json()["card"]["status"] == "pending", said.text
    assert held and _holds(seeded_db, rid) == held
    _post(db_client, rid, LUNCH)
    _run(seeded_db, rid)
    assert _live(seeded_db, rid) == [OTHERS]
    assert seen and not any(INSTRUCTION in text_ for text_ in seen)


def _holds(engine, rid):
    with engine.connect() as conn:
        return conn.scalars(text("""SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:rid AND h.released_at IS NULL ORDER BY h.code"""), dict(rid=rid)).all()


def test_reclassifying_one_card_opens_its_siblings(db_client, seeded_db, monkeypatch):
    """판단이 필요하고 근거도 없는 질문이 둘이면, 한 장에서 위험을 정할 때 두 카드가 다 풀려요. 근거 보류는 고친 답을 보낼 때 풀려요."""
    model(monkeypatch, _write)
    rid = _start(seeded_db, f"{UNSURE} {SHOES}")
    _run(seeded_db, rid)
    cards = _open_cards(seeded_db, rid)
    assert len(cards) == 2 and _holds(seeded_db, rid) == ["H3", "H3", "H6", "H6"]
    done = db_client.post(f"{BASE}/cards/{cards[0]['id']}/reclassify", headers=auth(seed.TEACHER),
                          json=dict(version=cards[0]["version"], risk_level="normal", reason="[TEST] 확인했어요"))
    assert done.status_code == 200, done.text
    assert _holds(seeded_db, rid) == ["H3", "H3"]
    states = [_send(db_client, card, "[TEST] 네, 살펴볼게요.") for card in _open_cards(seeded_db, rid)]
    assert states == ["awaiting_review", "sent_or_booked"] and not _holds(seeded_db, rid)


OTHER_CLASS = "[TEST] 옆 반 선생님과 상담하고 싶어요."


class WholeTalk(Literal):
    """업무는 지시문의 인용 범위로 나누고, 접수 전체의 권한 밖·위험은 대화 전체로 정하는 대역."""

    def json(self, system, user):
        if "text" in json.loads(user):
            return super().json(system, user)
        out, body = super().json(system, user), json.loads(user)["body"]
        marks = [MARKS.get(quote, {}) for quote in self.known if quote in body]
        return dict(out, **{k: next((m[k] for m in marks if m.get(k)), out[k]) for k in ("out_of_scope_kind", "risk_level")})


BEFORE = {"when": [WHEN], "others": [OTHERS], "other-class-then-when": [OTHER_CLASS, WHEN], "question": [SHOES],
          "meet-ride": [f"{MEET} {RIDE}"]}


@pytest.mark.parametrize("last", [THANKS, LUNCH, WHEN], ids=["thanks", "question", "when"])
@pytest.mark.parametrize("before", BEFORE.values(), ids=BEFORE)
@pytest.mark.parametrize("reader", [Reader, Literal, WholeTalk])
def test_consultation_request_reads_the_whole_talk_again(db_client, seeded_db, monkeypatch, reader, before, last):
    """상담 요청에 이어 쓰면 상담 조각을 보존하고 같은 상담의 때만 이어요. 문의·귀가·감사와 권한 밖 판단도 지켜요."""
    model(monkeypatch, _write)
    monkeypatch.setitem(JOBS, OTHER_CLASS, "consultation")
    monkeypatch.setitem(MARKS, OTHER_CLASS, dict(out_of_scope_kind="other_teacher"))
    rid = _start(seeded_db, before[0], "consultation")
    for body in (*before[1:], last):
        _run(seeded_db, rid, reader(OTHER_CLASS))
        _post(db_client, rid, body)
    _run(seeded_db, rid, reader(OTHER_CLASS))
    with seeded_db.connect() as conn:
        said = "\n".join(m["body"] for m in commands.messages(conn, ORG, rid))
    expected = _consultation_contract(before, last, reader)
    assert _consultation_state(seeded_db, rid, said, expected) == expected


def _consultation_contract(before, last, reader):
    """총괄이 실행 전에 정한 ㄱ~ㅇ. 기대는 입력만으로 계산하며 저장된 결과를 사용하지 않아요."""
    texts = [*before, last]
    def present(q):
        return any(q in t for t in texts)
    incomplete = texts.count(WHEN) > 1 and OTHER_CLASS not in before
    # OTHER_CLASS 뒤의 때는 이미 담임 검토가 맡아 제외할 수 있고, 나머지 중복은 어느 글인지 확인할 수 없어요
    blocked = [q for q in (OTHERS, OTHER_CLASS) if present(q)]
    consultation = [q for q in (MEET, WHEN) if present(q)]
    questions = [q for q in (SHOES, LUNCH) if present(q)]
    manual = present(OTHER_CLASS) and present(WHEN)
    whole_blocked = bool(blocked) and (not consultation and not questions or incomplete and reader is WholeTalk)
    status = "escalated" if whole_blocked else "needs_info" if consultation and not manual else "awaiting_review"
    return dict(status=status, consultation={q: 1 for q in consultation}, questions={q: 1 for q in questions},
                pickup=int(present(RIDE)), separated=not incomplete, blocked={q: True for q in blocked},
                auto_time=bool(consultation) and not manual and not whole_blocked)


def _consultation_state(engine, rid, said, expected):
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text("""SELECT d.work_type,d.evidence_start,d.evidence_end,r.kind,
            c.kind AS card_kind,(SELECT e.detail->'flags' FROM events e WHERE e.request_id=:rid
              AND e.detail->>'dispatch_id'=d.id::text AND e.detail ? 'flags' ORDER BY e.id DESC LIMIT 1) AS flags,
            (SELECT count(*) FROM consultation_slots s WHERE s.card_id=c.id AND s.status='proposed') AS slots
            FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id LEFT JOIN cards c ON c.id=r.card_id
            WHERE d.incident_id=:rid AND r.status IN ('pending','in_review','unassigned','on_hold')
              AND (c.id IS NULL OR c.status IN ('pending','in_review','unassigned','on_hold'))"""), dict(rid=rid)).mappings()]
        status = commands.get_request(conn, ORG, rid)["status"]
    for row in rows:
        spans = (row["flags"] or {}).get("consultation_spans") or [(row["evidence_start"], row["evidence_end"])]
        row["text"] = "\n".join(said[a:b] for a, b in spans)
    consult = [r for r in rows if r["work_type"] == "consultation" and r["kind"] != "director_report"]
    questions = [r for r in rows if r["work_type"] == "inquiry" and r["kind"] != "director_report"]
    # ㅅ의 전체 대화 대역은 전체 상담/사람 확인에도 질문을 보존할 수 있어요.
    def counts(qs, rs):
        return {q: sum(q in r["text"] for r in rs) for q in qs}
    return dict(status=status, consultation=counts(expected["consultation"], consult),
                questions=counts(expected["questions"], questions if expected["separated"] else rows),
                pickup=len(_requests(engine, "pickup")), separated=(not any(q in r["text"] for r in consult
                    for q in (SHOES, LUNCH, RIDE, THANKS))) if expected["separated"] else False,
                blocked={q: any(q in r["text"] and (r["kind"] == "director_report" or
                    (r["flags"] or {}).get("out_of_scope_kind")) and not r["slots"] for r in rows)
                    for q in expected["blocked"]}, auto_time=any(r["slots"] for r in rows))
