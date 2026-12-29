"""[TEST] 감독 재배정도 JSON 모드의 실제 전송 계약을 지켜요."""
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI

from agents.ask import About, Door
from agents.graphs.dispatch import _assign
from agents.llm import OpenAIModel


@pytest.mark.parametrize("instruction,allowed", [
    ({"from": "reply", "needed": "consultation", "reason": "보호자가 요청한 별도 업무"}, {"consultation"}),
    ({"from": "schedule", "needed": "inquiry", "reason": "보호자가 요청한 별도 업무"}, {"inquiry"}),
    ({"body": "[TEST] 사진을 확인해 주세요."}, {"photo"}),
])
def test_assignment_request_satisfies_json_mode(monkeypatch, instruction, allowed):
    requests, accepted, locations = [], [], []
    expected = sorted(allowed)

    def respond(request):
        data = json.loads(request.content)
        requests.append(data)
        assert data["response_format"] == {"type": "json_object"}
        present = {m["role"]: "json" in m["content"].lower() for m in data["messages"]}
        locations.append(present)
        if not any(present.values()):
            return httpx.Response(400, json={"error": {"message": "messages must contain json", "type": "invalid_request_error"}})
        accepted.append(data)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"jobs": expected})}}]})

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    with OpenAI(api_key="[TEST]", http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
        monkeypatch.setattr("openai.OpenAI", lambda **_: client)
        assert _assign(OpenAIModel("SUPERVISOR", retry_delays=()), instruction, allowed) == expected
    assert locations == [{"system": True, "user": False}]
    assert len(requests) == len(accepted) == 1, "[TEST] 400을 삼키고 인계 대역으로 끝나면 안 돼요"
    assert json.loads(requests[0]["messages"][1]["content"]) == {"jobs_available": expected, "instruction": instruction}


def test_assignment_failure_keeps_validated_fallback():
    from agents.llm import ModelError

    def fail(*_):
        raise ModelError("[TEST] BadRequestError")

    model = SimpleNamespace(json=fail)
    assert _assign(model, {"needed": "consultation"}, {"consultation"}) == ["consultation"]
    assert _assign(model, {"needed": "inquiry"}, {"consultation"}) == []
    assert _assign(model, {"body": "[TEST]"}, {"consultation"}) == []


@pytest.mark.parametrize("call_name", [
    "classify_request", "classify_items", "care_read", "read_preference",
    "consultation_summary", "missed_summary", "refusal_write", "refusal_check",
    "answer_gather", "note_gather", "answer_write", "reply_write", "staff_write",
    "note_write", "note_check", "memory_rule",
])
def test_call_site_messages_after_wrappers(monkeypatch, call_name):
    """실제 호출 입구와 감싸개를 거친 뒤 system/user 각각의 JSON 지시를 확인해요."""
    from datetime import date, datetime

    from agents import consultations
    from agents.graphs import answer, daily_note, gather, note_gather
    from agents.graphs.role_tools import SourceClassifier
    from agents.guardrails import refusal
    from app.core import missed, staff_ask
    from app.core.schedule import KST
    from app.modules.consultations import slots
    from app.modules.documents.reply_service import answer_model
    from app.modules.memories import memories
    from app.modules.requests import care_read, supervisor

    sent, locations = [], []
    outputs = {
        "consultation_summary": {"summary": "[TEST] 상담 요약"},
        "missed_summary": {"summary": ["첫째", "둘째", "셋째"]},
        "refusal_write": {"text": "[TEST]"},  # 두 줄 검증에서 끝내 작성 호출만 관측한다.
        "refusal_check": {"passed": True, "issues": []},
        "answer_gather": {"calls": [], "done": True},
        "note_gather": {"calls": [], "done": True},
        "note_write": {"child": None, "requests": []},
        "note_check": {"checks": [], "memo_has_other": False},
        "memory_rule": {"rule": None},
    }
    draft = {"text": "[TEST] 확인했어요.", "evidence": [{"chunk_id": 1, "quote": "확인"}]}

    def respond(request):
        data = json.loads(request.content)
        sent.append(data)
        assert data["response_format"] == {"type": "json_object"}
        present = {m["role"]: "json" in m["content"].lower() for m in data["messages"]}
        locations.append(present)
        assert present == {"system": True, "user": False}, (call_name, present)
        output = outputs.get(call_name, {})
        if call_name in {"answer_write", "reply_write", "staff_write"}:
            output = draft if len(sent) == 1 else {"passed": True, "issues": []}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(output)}}]})

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    with OpenAI(api_key="[TEST]", http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
        monkeypatch.setattr("openai.OpenAI", lambda **_: client)
        raw = OpenAIModel("SUPERVISOR", retry_delays=())
        masked = Door("답 쓰기", About(["민준"]), model=raw)
        day = date(2026, 12, 20)
        body = "민준 선생님께 문의해 주세요."
        toolbox = SimpleNamespace(specs=lambda: [])
        if call_name == "classify_request":
            supervisor.classify_request("inquiry", body, masked)
        elif call_name == "classify_items":
            scoped = supervisor.SupervisorModel(raw, ["민준"])
            supervisor.classify_items("inquiry", body, SourceClassifier(scoped, "inquiry", day))
        elif call_name == "care_read":
            care_read.propose("medication", body, ["medication_name"], masked)
        elif call_name == "read_preference":
            slots.read_preference("내일 오후", datetime(2026, 12, 20, tzinfo=KST), masked)
        elif call_name == "consultation_summary":
            consultations.summarize(body, stub=False, day=day)
        elif call_name == "missed_summary":
            assert missed.summary([{"id": "post", "body": body}], {})[2] == "ok"
        elif call_name == "refusal_write":
            refusal.compose("other_teacher")
        elif call_name == "refusal_check":
            assert answer._review(refusal._Checker("other_teacher"), "other_teacher", draft, [], 1, []) == []
        elif call_name == "answer_gather":
            assert gather.gather(body, toolbox, masked, today=day) == []
        elif call_name == "note_gather":
            assert note_gather.gather("지아", day.isoformat(), body, toolbox, masked) == []
        elif call_name in {"answer_write", "reply_write", "staff_write"}:
            if call_name == "reply_write":
                masked = answer_model("답 쓰기", About(["민준"]))
            elif call_name == "staff_write":
                masked = staff_ask.MaskedModel(masked)
            result = answer.write_answer(body, [{"chunk_id": 1, "content": "확인", "score": 1.0}],
                                         masked, masked, today=day)
            assert result["check_result"]["passed"] is True
        elif call_name in {"note_write", "note_check"}:
            child = {"display_name": "지아", "memo": body, "requests": []}
            payload = {"note_date": day.isoformat(), "activities": "놀이", "mask_names": ["민준"]}
            if call_name == "note_write":
                daily_note.write(raw, payload, child, [])
            else:
                daily_note.review(raw, payload, child, [])
        elif call_name == "memory_rule":
            assert memories.suggest_rule("time", [body], ["민준"]) is None
    count = 2 if call_name in {"answer_write", "reply_write", "staff_write"} else 1
    assert len(sent) == len(locations) == count, "[TEST] 오류 대역으로 끝나거나 재시도하면 실패해요"
    assert locations == [{"system": True, "user": False}] * count
    if call_name in {"classify_request", "classify_items", "care_read", "answer_gather", "note_gather",
                     "answer_write", "reply_write", "staff_write", "note_write", "note_check"}:
        assert "민준" not in sent[0]["messages"][1]["content"]
        assert "⟪아이1⟫" in sent[0]["messages"][1]["content"]


def test_transport_rejects_missing_json_instruction(monkeypatch):
    """음성 대조: JSON 직렬화만으로는 메시지의 json 낱말 조건을 충족하지 않아요."""
    from agents.llm import ModelError

    sent = []

    def reject(request):
        data = json.loads(request.content)
        sent.append({m["role"]: "json" in m["content"].lower() for m in data["messages"]})
        return httpx.Response(400, json={"error": {"message": "messages must contain json", "type": "invalid_request_error"}})

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    with OpenAI(api_key="[TEST]", http_client=httpx.Client(transport=httpx.MockTransport(reject))) as client:
        monkeypatch.setattr("openai.OpenAI", lambda **_: client)
        with pytest.raises(ModelError, match="BadRequestError"):
            OpenAIModel("SUPERVISOR", retry_delays=()).json("객체 하나로 답한다.", '{"body":"문의"}')
    assert sent == [{"system": False, "user": False}]
