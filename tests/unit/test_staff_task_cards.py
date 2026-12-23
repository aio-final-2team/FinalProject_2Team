"""[TEST] 선생님이 직접 쓴 글이 업무 카드를 묻는 것이면 AI가 카드를 고르고, 자료를 묻는 글은 지금처럼 자료로 답해요."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.graphs import answer
from agents.llm import ModelError
from app.core import staff_ask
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
    assert result == {"answer": f"위의 {buttons} 버튼에서 바로 볼 수 있어요.", "evidence": [], "conflict": False}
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


def test_button_names_match_the_screen():
    screen = (Path(__file__).resolve().parents[2] / "apps/web/src/v2/live/AskV2.tsx").read_text(encoding="utf-8")
    assert dict(re.findall(r'\{ key: "(\w+)", label: "([^"]+)" \}', screen)) == staff_ask.TASK_LABELS
