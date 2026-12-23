"""[TEST] 교직원 업무 배정도 JSON 응답 모드의 전송 조건을 지킨다."""

import json

import httpx
import pytest
from openai import BadRequestError

from agents.ask import NO_PERSON
from agents.graphs.dispatch import _assign
from agents.llm import OpenAIModel
from app.modules.orchestration.staff_instructions import _Planner


@pytest.mark.parametrize("jobs", [("inquiry",), ("consultation", "consult_prep")])
def test_staff_planner_requests_json_before_assigning(monkeypatch, jobs):
    proposal = dict(jobs=list(jobs), risk_level="normal", urgency="normal")
    calls = []

    def send(self, system, user):
        calls.append((self.role, system, json.loads(user)))
        if "json" not in (system + user).lower():
            response = httpx.Response(400, request=httpx.Request("POST", "https://example.test/chat/completions"))
            raise BadRequestError("'messages' must contain the word 'json' to use json_object",
                                  response=response, body={"param": "messages"})
        return json.dumps(proposal)

    monkeypatch.setattr(OpenAIModel, "_call", send)
    planner = _Planner(NO_PERSON)
    allowed = {"inquiry", "consultation", "consult_prep"}
    instruction = {"body": "[TEST] 내일 면담에 필요한 자료를 준비해 주세요.", "today": "2026-12-09"}

    assert _assign(planner, instruction, allowed) == list(jobs)
    assert planner.proposal == proposal
    assert len(calls) == 1 and calls[0][0] == "SUPERVISOR"
    assert calls[0][2] == dict(jobs_available=sorted(allowed), instruction=instruction)
