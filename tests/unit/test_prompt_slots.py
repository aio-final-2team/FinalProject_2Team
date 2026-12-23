"""[TEST] 지시문에 안 채운 칸이 남으면 보내지 않고, 보호자 글에 든 중괄호는 그대로 보내요."""

import json
from types import SimpleNamespace

import pytest

from agents import llm
from agents.graphs import answer


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def create(**call):
        calls.append(call["messages"])
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr("openai.OpenAI", lambda **_: client)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    return calls


def test_unfilled_prompt_is_not_sent(sent):
    common = answer._prompt("common.md", "# 공통 규칙")
    assert all(slot in common for slot in llm.PROMPT_SLOTS)
    with pytest.raises(llm.ModelError, match="today"):
        llm.OpenAIModel("DOCUMENT").json(common, "{}")
    with pytest.raises(llm.ModelError), llm.model_call("test", "PHOTO", system=common):
        sent.append("사진 글 제안처럼 직접 부르는 자리도 같은 문을 지나요")
    assert sent == []


def test_braces_in_user_text_and_json_examples_are_sent(sent):
    system = "".join(path.read_text(encoding="utf-8") for path in answer.PROMPTS.glob("*.md") if path.name != "README.md")
    question = json.dumps({"question": '{이름} 넣는 곳에 {today}라고 떠요. {"a": 1}'}, ensure_ascii=False)
    llm.OpenAIModel("DOCUMENT").json(system.replace("{today}", "2026-12-22(화)"), question)
    assert [message["content"] for message in sent[0]][1] == question
