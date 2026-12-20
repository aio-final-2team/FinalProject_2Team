"""[TEST] 감독 재배정도 JSON 모드의 실제 전송 계약을 지켜요."""
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI

from agents.graphs.dispatch import _assign
from agents.llm import OpenAIModel


@pytest.mark.parametrize("instruction,allowed", [
    ({"from": "reply", "needed": "consultation", "reason": "보호자가 요청한 별도 업무"}, {"consultation"}),
    ({"from": "schedule", "needed": "inquiry", "reason": "보호자가 요청한 별도 업무"}, {"inquiry"}),
    ({"body": "[TEST] 사진을 확인해 주세요."}, {"photo"}),
])
def test_assignment_request_satisfies_json_mode(monkeypatch, instruction, allowed):
    requests, accepted = [], []
    expected = sorted(allowed)

    def respond(request):
        data = json.loads(request.content)
        requests.append(data)
        assert data["response_format"] == {"type": "json_object"}
        if not any("json" in m["content"].lower() for m in data["messages"]):
            return httpx.Response(400, json={"error": {"message": "messages must contain json", "type": "invalid_request_error"}})
        accepted.append(data)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"jobs": expected})}}]})

    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    with OpenAI(api_key="[TEST]", http_client=httpx.Client(transport=httpx.MockTransport(respond))) as client:
        monkeypatch.setattr("openai.OpenAI", lambda **_: client)
        assert _assign(OpenAIModel("SUPERVISOR", retry_delays=()), instruction, allowed) == expected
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
