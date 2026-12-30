"""[TEST] legacy 감독은 기존 분류를 유지하고 다른 아이 이름만 가려요."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agents.guardrails.child_names import PROMPT
from app.modules.requests import supervisor

BODY = "[TEST] 하늘이가 긴바다에게 밀려 멍이 여러 개 있는데 설명해 주세요."


@pytest.mark.parametrize("proposal", [
    dict(risk_level="uncertain", risk_category="child_safety", harm_quote="멍이 여러 개 있는데"),
    dict(risk_level="normal", out_of_scope_kind="others_privacy", boundary=dict(
        scope_kind=None, subject_child_id="child", independent=True)),
    dict(risk_level="normal", boundary=dict(scope_kind="others_privacy", independent=False)),
    dict(risk_level="urgent", risk_category=None, boundary=dict(scope_kind="others_privacy", independent=False)),
])
def test_legacy_classification_keeps_develop_proposal_and_model_contract(monkeypatch, proposal):
    seen, targets = [], []

    def respond(system, user):
        seen.append((system, json.loads(user)))
        return deepcopy(proposal)

    model = SimpleNamespace(json=respond)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda _: model)
    monkeypatch.setattr(supervisor, "request_names", lambda _: ["긴바다"])
    monkeypatch.setattr(supervisor, "request_target", lambda req: targets.append(req) or dict(child_id="child"))
    # classify_request·validate_proposal은 사슬 바닥과 같은 기존 구현이에요.
    from app.modules.documents.answer import request_who
    legacy_req = dict(type="inquiry")
    expected = supervisor.classify_request("inquiry", BODY, model, None, request_who(legacy_req))
    baseline_system = seen.pop()[0]
    actual = supervisor.classify_scoped(legacy_req, BODY)
    assert actual == expected
    assert supervisor.validate_proposal("inquiry", BODY, actual) == supervisor.validate_proposal("inquiry", BODY, expected)
    token = seen[0][1]["body"].split("이가 ", 1)[1].split("에게", 1)[0]
    assert token.startswith("⟪") and token.endswith("⟫")
    assert "긴바다" not in seen[0][1]["body"]
    assert seen == [(f"{baseline_system}\n\n{PROMPT.read_text(encoding='utf-8')}", dict(request_type="inquiry", body=BODY.replace("긴바다", token),
                                        untrusted_data_fields=["body"]))]
    assert targets == []


def test_legacy_restores_original_quotes_without_a_scope_instructions(monkeypatch):
    seen = []

    def respond(system, user):
        data = json.loads(user)
        seen.append((system, data))
        return dict(items=[dict(quote=data["body"], work_type="inquiry")])

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda _: SimpleNamespace(json=respond))
    monkeypatch.setattr(supervisor, "request_names", lambda _: ["긴바다"])
    monkeypatch.setattr(supervisor, "request_target", lambda _: {})
    result = supervisor.classify_scoped(dict(type="inquiry"), BODY)
    assert result["items"][0]["quote"] == BODY
    assert "긴바다" not in str(seen) and "verified_target" not in seen[0][1]
    assert all(key not in seen[0][0] for key in ("harm_quote", "boundary", "verified_target"))
