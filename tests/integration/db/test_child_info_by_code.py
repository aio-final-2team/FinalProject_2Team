"""[TEST] 민감한 아이 정보를 묻는 문의는 코드가 기록을 열고, 내용은 어느 AI에도 가지 않는다."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from agents.llm import OpenAIModel
from app.api.schemas.requests import CareDecisionIn
from app.core import users
from app.mock import seed
from app.modules.cards import card_views, commands as cards
from app.modules.documents import reply_service as reply
from app.modules.memories import saved_answers
from app.modules.requests import care, commands
from tests.integration.db.test_a_dispatch_store import ORG
from tests.integration.db.test_a_reply import run, run_all, start
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_fx_fail_care_inquiry import TODAY, intake

SECRETS = ("해열제", "투약 완료", "콧물", "견과류", "무릎")
RECORD = "[TEST] 콧물이 나고 무릎이 까졌어요"


@pytest.fixture
def sent(monkeypatch):
    """작성·검사·자료 찾는 AI로 나간 글 전부."""
    calls = []

    def respond(self, system, user):
        calls.append(user)  # 지시문에는 투약·귀가 규칙 낱말이 있어 자료만 본다
        data = json.loads(user)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        if self.role == "GATHER":
            return dict(calls=[], done=True)
        doc = next((c for c in data["chunks"] if "준비물은 물통" in c["content"]), None)
        return dict(text="물통을 챙겨 주세요.", evidence=[dict(chunk_id=doc["chunk_id"], quote="준비물은 물통")]) if doc else dict(
            text="", evidence=[], no_evidence=True)

    monkeypatch.setattr(reply._Model, "json", respond)
    monkeypatch.setattr(OpenAIModel, "json", respond)
    return calls


def records(conn):
    conn.execute(text("""INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,author_id,body)
        VALUES (:o,:r,:c,:d,:t,:b)"""), dict(o=ORG, r=seed.CLASS_STAR, c=seed.CHILD, d=TODAY, t=seed.TEACHER, b=RECORD))
    conn.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
        VALUES (:o,:p,:c,'care_note','견과류를 못 먹어요',CAST(:s AS jsonb),'confirmed')"""),
        dict(o=ORG, p=seed.PARENT, c=seed.CHILD, s='{"category": "알레르기"}'))


def ask(engine, body, plan):
    with engine.begin() as conn:
        rid = start(conn, body=body)
    result, = run(engine, rid, Reader({"items": [dict(plan, work_type="inquiry", quote=body)], **plan}))
    with engine.connect() as conn:
        card = cards.get_card(conn, ORG, conn.scalar(text("SELECT id FROM cards WHERE request_id=:r"), dict(r=rid)))
    return result, card


def test_medication_line_keeps_confirmed_apart_from_done(seeded_db, sent):
    def answer():
        return ask(seeded_db, "[TEST] 오늘 약 먹었나요?", {"child_info": "medication"})

    label = f"{TODAY.month}월 {TODAY.day}일에 접수된 투약 요청"
    result, card = answer()
    assert card["draft"]["text"] == f"{label}은 없어요." and not result.holds
    detail = card_views.detail(users.get_user(seed.TEACHER), card["id"])
    assert "no_evidence" not in detail["warnings"]
    with seeded_db.begin() as conn:
        target = intake(conn, kind="medication", day=TODAY, body="점심 뒤 해열제 부탁드려요")
        intake(conn, kind="pickup", day=TODAY)
    teacher = users.get_user(seed.TEACHER)
    care.decision(teacher, target, CareDecisionIn(decision="confirm", version=1))
    draft = answer()[1]["draft"]
    assert "아직 투약 완료 표시 전" in draft["text"] and "완료로" not in draft["text"] and "귀가" not in draft["text"]
    care.decision(teacher, target, CareDecisionIn(decision="complete", version=1, result_line="잘 먹었어요 010-1234-5678"))
    result, card = answer()
    assert "투약 완료로 표시돼 있어요" in card["draft"]["text"] and "잘 먹었어요" in card["draft"]["text"]
    assert "010-1234" not in card["draft"]["text"] and not result.holds and card["check_result"]["passed"]
    assert card["draft"]["care_evidence"][0]["request_id"] == str(target)
    assert not sent


def test_records_and_memos_are_for_the_teacher_only(seeded_db, sent):
    with seeded_db.begin() as conn:
        records(conn)
    result, card = ask(seeded_db, "[TEST] 오늘 아픈 데는 없었나요?", {"child_info": "other"})
    assert not sent and not result.holds and not card["draft"].get("text") and not card["draft"]["no_evidence"]
    assert "견과류" not in json.dumps(dict(card), ensure_ascii=False, default=str) and "teacher_note" not in card["draft"]
    detail = card_views.detail(users.get_user(seed.TEACHER), card["id"])
    assert detail["evidence"][0]["quote"] == RECORD and not detail["warnings"]
    problem = detail["card"]["check_result"]["issues"][0]["problem"]
    assert "관찰 기록" in problem and "돌봄 메모에 기록이 있어요" in problem


@pytest.mark.parametrize("plan, told", [
    ({"child_info": "other"}, "관찰 기록, 보호자가 확인한 돌봄 메모도 보고 나머지 질문에"),
    ({"child_info": "medication", "items": []}, "다른 질문이 더 있으면"),
])
def test_status_line_alone_is_not_a_finished_answer(seeded_db, sent, plan, told):
    """상태 줄이 물은 것의 전부가 아닐 수 있으면 초안은 두고 검사 통과로 보이지 않게 한다."""
    body, day = "[TEST] 약은 전달됐나요? 열은 없었나요?", {"date": str(TODAY)}
    with seeded_db.begin() as conn:
        records(conn)
        intake(conn, kind="medication", day=TODAY, body="점심 뒤 해열제 부탁드려요")
    reads = [dict(tool=tool, quote=body, args=day) for tool in ("care", "child_records")]
    _, card = ask(seeded_db, body, dict(plan, care_sources=reads))
    issue, = card["check_result"]["issues"]
    assert "투약 요청은 아직 선생님 확인 전" in card["draft"]["text"] and not card["check_result"]["passed"]
    assert issue["field"] == "누락" and "투약·귀가 상태만 있어요" in issue["problem"] and told in issue["problem"]
    assert RECORD not in issue["problem"] and not sent


def test_no_record_is_said_to_be_missing(seeded_db, sent):
    result, card = ask(seeded_db, "[TEST] 오늘 다친 데는 없었나요?", {"child_info": "other"})
    assert "기록과 알림장이 없어요" in card["check_result"]["issues"][0]["problem"]
    assert [h.code for h in result.holds] == ["H3"] and not sent


def test_a_day_nobody_picked_is_told_to_the_teacher(seeded_db, sent):
    """접수 AI가 날짜를 빠뜨리면 받은 날을 열되, 물은 날이 아닐 수 있다고 알린다."""
    with seeded_db.begin() as conn:
        records(conn)
    today = f"{TODAY.month}월 {TODAY.day}일"
    _, card = ask(seeded_db, "[TEST] 지난주에 기침했다던데 원에서는요?", {"child_info": "other", "topic_key": "health_hygiene"})
    problem = card["check_result"]["issues"][0]["problem"]
    assert f"어느 날을 물었는지 정하지 못해 {today} 기록만 열었어요" in problem and not sent


def test_days_without_a_request_are_told_in_one_line(seeded_db, sent):
    body, first = "[TEST] 지난주에 약 먹은 날이 언제예요?", TODAY - timedelta(days=6)
    with seeded_db.begin() as conn:
        intake(conn, kind="medication", day=TODAY - timedelta(days=3), body="점심 뒤 해열제 부탁드려요")
    span = dict(tool="care", quote=body, args=dict(date=str(first), until=str(TODAY - timedelta(days=1))))
    _, card = ask(seeded_db, body, {"child_info": "medication", "care_sources": [span]})
    asked, none = card["draft"]["text"].splitlines()
    day = lambda n: f"{(d := TODAY - timedelta(days=n)).month}월 {d.day}일"
    assert asked.startswith(f"{day(3)}에 접수된 투약 요청")
    assert none == f"{day(6)}~{day(4)}·{day(2)}~{day(1)}에 접수된 투약 요청은 없어요." and not sent


def test_mixed_question_sends_only_the_other_part_to_models(seeded_db, sent, monkeypatch):
    upload(f"{EVENT} 준비물은 물통")
    with seeded_db.begin() as conn:
        records(conn)
        intake(conn, kind="medication", day=TODAY, body="점심 뒤 해열제 부탁드려요")
        first, second = "[TEST] 오늘 약 먹었나요?", f"{EVENT} 준비물은 뭐예요?"
        rid = start(conn, body=f"{first} {second}")
    base = dict(work_type="inquiry", intent="ask", risk_level="normal")
    run_all(seeded_db, rid, Reader({"items": [dict(base, quote=first, topic_key="health_hygiene", child_info="medication"),
                                              dict(base, quote=second, topic_key="belongings", child_info=None)]}))
    with seeded_db.connect() as conn:
        texts = " ".join(conn.scalars(text("SELECT draft->>'text' FROM cards WHERE request_id=:r"), dict(r=rid)))
        monkeypatch.setattr(saved_answers.embedding, "enabled", lambda: True)
        monkeypatch.setattr(saved_answers.embedding, "embed", lambda _: pytest.fail("참고 답으로 저장하지 않는다"))
        req = commands.get_request(conn, ORG, rid)
        for card in conn.scalars(text("SELECT id FROM cards WHERE request_id=:r"), dict(r=rid)).all():
            card = cards.get_card(conn, ORG, card)
            plain = dict(card, draft={"text": card["draft"].get("text")}, check_result=None)
            saved_answers.remember_answer(users.get_user(seed.TEACHER), plain, req, plain["draft"])
    assert "투약 요청은 아직 선생님 확인 전" in texts and "물통을 챙겨 주세요." in texts
    assert sent and not any(word in call for call in sent for word in ("해열제", "콧물", "견과류", "투약 요청은"))


def test_rule_question_is_unchanged(seeded_db, sent):
    upload(f"{EVENT} 준비물은 물통")
    result, card = ask(seeded_db, f"[TEST] {EVENT} 준비물은 뭐예요?", {"child_info": None})
    assert card["draft"]["text"] == "물통을 챙겨 주세요." and "teacher_note" not in card["draft"] and len(sent) == 3
