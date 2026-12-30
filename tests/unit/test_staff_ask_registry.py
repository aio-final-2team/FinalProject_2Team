"""[TEST] 교직원 문맥도 기존 자리 표와 바깥 전송 규칙으로 확인해요."""

import json
from types import SimpleNamespace

import pytest

from agents.llm import ModelError
from app.core import staff_ask
from tests.integration.db import test_ai_call_sites as registry


def test_staff_conversation_is_registered_as_reusing_existing_doors():
    registry.test_every_call_place_is_in_the_table()


@pytest.mark.parametrize("conversation", [None, {}, {"recent": [], "pending_actions": []},
    {"recent": [{"question": "[TEST] 앞 질문"}], "pending_actions": []}])
@pytest.mark.parametrize("failure", [None, ModelError, RuntimeError])
def test_forwarding_keeps_input_output_exception_and_one_call(conversation, failure):
    calls, output = [], object()
    error = failure("[TEST] 모델 실패") if failure else None
    system = "[TEST] 기존 지시"
    user = '{ "question": "[TEST] 질문", "untrusted_data_fields": ["question"] }' if conversation else "[TEST] JSON이 아닌 원문도 그대로"

    def reply(s, u):
        calls.append((s, u))
        if error:
            raise error
        return output

    model = staff_ask.ConversationModel(SimpleNamespace(json=reply), conversation)
    if error:
        with pytest.raises(failure) as caught:
            model.json(system, user)
        assert caught.value is error
    else:
        assert model.json(system, user) is output
    if conversation:
        expected = json.loads(user)
        expected.update(staff_context=conversation, untrusted_data_fields=["question", "staff_context"])
        assert calls == [(system + staff_ask.CONVERSATION_RULE, json.dumps(expected, ensure_ascii=False))]
    else:
        assert calls == [(system, user)]


def test_invalid_context_payload_fails_before_calling_the_model():
    calls = []
    model = staff_ask.ConversationModel(SimpleNamespace(json=lambda *args: calls.append(args)), {"recent": []})
    with pytest.raises(json.JSONDecodeError):
        model.json("[TEST] 지시", "[TEST] 잘못된 JSON")
    assert calls == []


@pytest.mark.parametrize("role", ["teacher", "director"])
def test_registered_context_route_masks_all_three_doors_at_the_outer_edge(monkeypatch, role):
    from app.modules.documents import staff_ask as documents

    edge = registry.Edge()
    edge.answers.update({
        "자료 찾기": dict(calls=[dict(tool="documents", args=dict(doc_type="notice", query="준비물"))], done=True),
        "답 쓰기": dict(text="수건이에요.", evidence=[dict(chunk_id=7, quote="수건")], no_evidence=False, conflict=False),
        "답 검사": dict(passed=True, issues=[]),
    })
    outside = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=edge.chat)))
    monkeypatch.setattr("openai.OpenAI", lambda **_: outside)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    user = SimpleNamespace(id="[TEST] staff", org_id="[TEST] org", role=role)
    monkeypatch.setattr(registry.users, "get_user", lambda _: user)
    chunk = dict(chunk_id=7, content="준비물은 수건이에요.", document_title="[TEST] 안내", score=1.0)
    # DB에서 자료/명부를 읽는 계층만 대역으로 두고, 문맥 조립·가림·그래프·Door·바깥 통신은 그대로 지나가요.
    monkeypatch.setattr(documents, "ask", lambda who, question, **kwargs: staff_ask.respond(
        question, lambda *_: [chunk], {7: dict(title="[TEST] 안내")}, names=("하늘", "노을", "바다"),
        role=who.role, context_user=who, **kwargs))
    registry.test_what_each_call_sends(SimpleNamespace(edge=edge), None, "교직원_앞말_질문")
