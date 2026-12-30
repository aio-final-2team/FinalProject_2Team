"""[TEST] 선생님이 직접 쓴 글이 업무 카드를 묻는 것이면 AI가 카드를 고르고, 자료를 묻는 글은 지금처럼 자료로 답해요."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

from agents.graphs import answer
from agents.llm import ModelError
from app.api.schemas.staff_ask import StaffAskOut
from app.core import staff_ask
from app.core.schedule import KST
from app.modules.documents.tools import RequestToolbox, StaffToolbox

DOC = {"chunk_id": 7, "document_title": "[TEST] 안내", "location": "준비물", "score": 0.6, "content": "준비물은 앞치마예요."}
SOURCES = {7: {"document_id": "d", "title": "[TEST] 안내", "location": "준비물", "effective_date": None}}
FROM_DOC = {"answer": "앞치마예요.", "evidence": [SOURCES[7]], "conflict": False}
FIND = {"tool": "documents", "args": {"doc_type": "notice", "query": "준비물"}}
card = lambda task: {"tool": "open_task", "args": {"task": task}}  # noqa: E731


def ask(monkeypatch, *rounds):
    """정해 둔 차례대로 고르는 '자료 찾는 AI'로 한 번 묻고, 응답과 부른 모델을 돌려줘요."""
    used, rounds = [], list(rounds)

    def reply(role):
        used.append(role)
        if role == "GATHER":
            step = rounds.pop(0) if rounds else []
            if isinstance(step, Exception):
                raise step
            return {"calls": step, "done": not step}
        if role == "CHECKER":
            return {"passed": True, "issues": []}
        return {"text": "앞치마예요.", "evidence": [{"chunk_id": 7, "quote": DOC["content"]}], "no_evidence": False, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda system, user: reply(role)))
    return staff_ask.respond("[TEST] 질문", lambda kind, query: [DOC] if kind == "notice" else [], SOURCES), used


@pytest.mark.parametrize(("picked", "buttons"), [
    (["left"], "'남은 업무'"), (["consult", "today", "today"], "'오늘 일정', '상담 준비'")])
def test_only_cards_ends_after_one_call(monkeypatch, picked, buttons):
    result, used = ask(monkeypatch, [card(task) for task in picked])
    assert result == {"answer": f"위의 {buttons} 버튼에서 바로 볼 수 있어요.", "evidence": [], "conflict": False,
                      "task_keys": [key for key in staff_ask.TASK_LABELS if key in picked], "display_answer": ""}
    assert used == ["GATHER"]


@pytest.mark.parametrize("rounds", [
    ([card("today"), FIND],), ([FIND], [card("today")]),  # 자료도 같이 찾으면 순서와 상관없이 자료로 답해요
    ([card("내일")],), ([card(["today"])],), ([{"tool": "open_task", "args": {}}],),  # 없는 카드는 열지 않아요
    (ModelError("[TEST]"),)])
def test_otherwise_answers_from_documents(monkeypatch, rounds):
    result, used = ask(monkeypatch, *rounds)
    assert result == FROM_DOC and used[-2:] == ["DOCUMENT", "CHECKER"]


def test_fixed_search_never_opens_cards(monkeypatch):
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    assert ask(monkeypatch, [card("left")]) == (FROM_DOC, ["DOCUMENT", "CHECKER"])


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_parent_requests_have_no_card_tool(kind):
    box = RequestToolbox({"type": kind, "org_id": "org", "child_id": "child"})
    assert "open_task" in {spec["name"] for spec in StaffToolbox(None).specs()} - {spec["name"] for spec in box.specs()}
    with pytest.raises(ValueError, match="없는 도구"):
        box.call("open_task", {"task": "left"})


def test_task_keys_are_the_ones_the_screen_opens():
    """화면은 안내 문장이 아니라 task_keys로 카드를 열어요. 서버·응답 계약·화면이 아는 키가 같아야 해요."""
    screen = (Path(__file__).resolve().parents[2] / "apps/web/src/api/staff.ts").read_text(encoding="utf-8")
    known = re.search(r"export type StaffTask = ([^;]+);", screen)[1]
    contract = get_args(get_args(StaffAskOut.model_fields["task_keys"].annotation)[0])
    assert set(re.findall(r'"(\w+)"', known)) == set(contract) == set(staff_ask.TASK_LABELS)


def test_care_question_is_answered_by_code_from_requests(monkeypatch):
    """AI는 투약·귀가 질문이라는 것만 고르고, 아이·시간·글은 코드가 써요. '알림장 준비'로 잘못 보내던 것."""
    today = datetime.now(KST)
    rows = [dict(type="medication", child_name="[TEST]하늘", medication_time="12:30", title="해열제 5ml 먹여 주세요", status="received", created_at=today),
            dict(type="medication", child_name="[TEST]새봄", medication_time="09:10", title="감기약이요", status="assigned",
                 created_at=today - timedelta(days=1))]
    sent = []
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(
        json=lambda system, user: sent.append(user) or {"calls": [card("care")], "done": False}))
    result = staff_ask.respond("[TEST] 오늘 약 먹일 아이 있어?", lambda *_: [], {}, care=lambda: rows)
    asked = today - timedelta(days=1)
    assert result["evidence"] == [] and result["answer"].splitlines() == [
        "투약 1건", "· [TEST]하늘 · 12:30 · “해열제 5ml 먹여 주세요” · 확인 전", "", "오늘 남은 하원 요청은 없어요.", "",
        "날이 지났는데 완료하지 않은 투약 1건", f"· {asked.month}월 {asked.day}일 · [TEST]새봄 · 09:10 · “감기약이요” · 확인함, 아직 완료 전", "",
        "날이 지난 요청은 아이 화면에서 완료할 수 있어요."]
    assert len(sent) == 1 and "해열제" not in sent[0] and "하늘" not in sent[0]


def test_care_with_other_cards_names_them_too(monkeypatch):
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(
        json=lambda system, user: {"calls": [card("care"), card("left")], "done": False}))
    row = dict(type="pickup", child_name="[TEST]하늘", title="[TEST] 할머니가 가요", status="received", created_at=datetime.now(KST))
    cards = "위의 '남은 업무' 버튼에서 바로 볼 수 있어요."
    assert staff_ask.respond("[TEST] 질문", lambda *_: [], {})["answer"] == cards  # 없으면 카드만
    assert staff_ask.respond("[TEST] 질문", lambda *_: [], {}, care=lambda: [row])["answer"] == (
        "아직 안 끝난 하원 1건도 있어요. ‘오늘 케어’ 화면에서 확인해 주세요.\n" + cards)


def test_a_line_the_director_chose_is_shown_with_its_own_document_even_with_a_phone_number(monkeypatch):
    lost, now = "상담 주간은 12월 7일부터예요.", "상담 주간은 12월 14일부터예요. 문의 010-1234-5678"
    chunk = DOC | {"content": lost, "open_lines": [dict(text=lost, value="12월 7일", state="바뀜", now=now, now_chunk_id=11)]}
    kept = {"document_id": "n", "title": "[TEST] 새 안내", "location": "본문", "effective_date": None}
    sent = []

    def reply(role, user):
        if role == "GATHER":
            return {"calls": [], "done": True}
        sent.append(user)
        if role == "CHECKER":
            return {"passed": True, "issues": []}
        line, = json.loads(user)["chunks"][0]["open_lines"]  # AI는 받은 글을 그대로 인용한다
        return {"text": "12월 14일부터예요.", "evidence": [{"chunk_id": 7, "quote": line["now"]}], "no_evidence": False, "conflict": False}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **_: SimpleNamespace(json=lambda system, user: reply(role, user)))
    result = staff_ask.respond("[TEST] 상담 언제예요?", lambda kind, query: [chunk] if kind == "notice" else [], SOURCES | {11: kept})
    assert result == {"answer": "12월 14일부터예요.", "evidence": [kept], "conflict": False}
    assert not any("010-1234" in text for text in sent)


def test_care_count_with_cards_uses_today_like_the_open_list(monkeypatch):
    monkeypatch.setattr('agents.ask.OpenAIModel', lambda role, **_: SimpleNamespace(
        json=lambda *_: {'calls': [card('care'), card('left')], 'done': False}))
    now = datetime.now(KST)
    row = dict(type='medication', child_name='[TEST]하늘', title='[TEST] 약', status='received', created_at=now)
    rows = [{**row, 'care_date': (now + timedelta(days=d)).date()} for d in (-1, 0, 1)]
    result = staff_ask.respond('[TEST] 오늘 할 일', lambda *_: [], {}, care=lambda: rows)
    assert '투약 1건' in result['answer']
    assert '투약 3건' not in result['answer']
