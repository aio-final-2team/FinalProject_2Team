"""[TEST] 위해 근거는 원문에 있을 때만 승격하며 기존 위험을 내리지 않아요."""

import json
from types import SimpleNamespace

import pytest

from app.modules.requests import supervisor


@pytest.mark.parametrize("quote", [None, "", " ", True, [], {}, "없는 위해 구절"])
def test_invalid_or_absent_harm_evidence_does_not_invent_urgency(quote):
    proposal = dict(risk_level="uncertain", risk_category="child_safety", harm_quote=quote)
    model = supervisor.SupervisorModel(SimpleNamespace(json=lambda *_: proposal), [])
    assert model.json("[TEST]", json.dumps(dict(request_type="inquiry", body="[TEST] 안전하게 지내나요?"))) == proposal


def test_harm_review_uses_masked_original_without_changing_pieces():
    seen = []
    body = "[TEST] 긴바다에게 밀려 멍이 여러 개 있는데 설명해 주세요."

    def respond(system, user):
        data = json.loads(user)
        seen.append((system, data))
        assert "긴바다" not in system + str(data)
        if "lines" in data:
            return {"yes": True}
        return dict(risk_level="uncertain", items=[dict(quote=data["body"], work_type="inquiry")],
                    harm_quote=data["body"].removeprefix("[TEST] ").split(" 설명해", 1)[0])

    model = supervisor.SupervisorModel(SimpleNamespace(json=respond), ["긴바다"])
    proposal = model.json("[TEST]", json.dumps(dict(request_type="inquiry", body=body)))
    fields = supervisor.validate_proposal("inquiry", body, proposal)
    assert (fields["risk_level"], fields["risk_category"], fields["urgency"]) == ("urgent", "child_safety", "urgent")
    assert proposal["items"][0]["quote"] == body and len(seen) == 2
    assert proposal["harm_quote"] == "긴바다에게 밀려 멍이 여러 개 있는데"
    assert "harm_quote" in seen[0][0] and "부정" in seen[0][0]


def test_non_request_model_call_preserves_its_contract():
    seen = []
    model = supervisor.SupervisorModel(SimpleNamespace(json=lambda system, user: seen.append(system) or {}), [])
    assert model.json("[TEST] 배정", json.dumps(dict(instruction="[TEST]"))) == {}
    assert seen == ["[TEST] 배정"]
