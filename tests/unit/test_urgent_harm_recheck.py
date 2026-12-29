"""[TEST] 첫 긴급 판단도 아이 안전에 한해 한 번만 다시 확인해요."""
import json
from types import SimpleNamespace

import pytest

from app.modules.requests import supervisor as sv

BODY = "[TEST] 다쳤을 때 바를 연고는 원에 있나요?"
NORMAL = dict(risk_level="normal", urgency="normal", risk_category=None, out_of_scope_kind=None,
              intent="ask", child_info=None)
URGENT = NORMAL | dict(risk_level="urgent", urgency="urgent", risk_category="child_safety")


def read(first, answer=False, *, kind="inquiry", fresh=(), prior=(), body=BODY):
    calls = []
    def reply(system, user):
        data = json.loads(user)
        calls.append((system, data))
        if "lines" not in data:
            return first
        if isinstance(answer, Exception):
            raise answer
        return dict(yes=answer)
    proposal = sv.SupervisorModel(SimpleNamespace(json=reply), []).json("[TEST]", json.dumps(dict(
        request_type=kind, body=body, new_harm=fresh, prior_harm=prior)))
    return proposal, calls


@pytest.mark.parametrize("kind", ["inquiry", "complaint", "consultation"])
@pytest.mark.parametrize("prior", [[], ["[TEST] 자꾸 다쳐서 와요."]])
@pytest.mark.parametrize("category", [None, "child_safety"])
def test_clear_no_lowers_whole_and_every_item_with_a_server_review_marker(kind, prior, category):
    items = [dict(URGENT, work_type=kind, quote=BODY), dict(NORMAL, work_type=kind, quote="[TEST] 물통은요?")]
    first = dict(URGENT, risk_category=category, items=items)
    result, calls = read(first, kind=kind, prior=prior)
    assert len(calls) == 2
    for part in (result, *result["items"]):
        assert (part["risk_level"], part["urgency"], part["risk_category"]) == ("normal", "normal", None)
        assert sv.harm_reviewed(part)
        assert sv.validate_proposal(kind, BODY, part)["risk_level"] == "normal"
    assert first["risk_level"] == items[0]["risk_level"] == "urgent"
    system, data = calls[1]
    if prior:
        assert sv.PRIOR_HARM in system and data["lines"] == [*prior, BODY]
    else:
        assert sv.NEW_HARM in system and data["lines"] == [BODY] and data["context"] == {"text": BODY}


@pytest.mark.parametrize("answer", [True, None, 0, "false", TimeoutError("[TEST]")])
def test_yes_unclear_or_failed_review_preserves_the_first_urgent_answer(answer):
    first = dict(URGENT, items=[dict(URGENT, work_type="inquiry", quote=BODY)])
    result, calls = read(first, answer)
    assert result == first and len(calls) == 2
    assert not sv.harm_reviewed(result)


@pytest.mark.parametrize("category", ["privacy_leak", "staff_attack", "legal_external"])
def test_other_urgent_risks_are_not_asked_or_lowered(category):
    first = dict(URGENT, risk_category=category)
    result, calls = read(first)
    assert result == first and len(calls) == 1
    # 다친 일까지 옮겼으면 다시 묻지 않고 아이 안전으로 올린다
    result, calls = read(dict(first, harm_quote=BODY))
    assert (result["risk_level"], result["risk_category"], len(calls)) == ("urgent", "child_safety", 1)


def test_lowering_a_quoted_harm_keeps_what_the_first_answer_said_about_scope():
    first = dict(NORMAL, risk_level="uncertain", harm_quote=BODY, out_of_scope_kind="other_family", intent="record")
    result, calls = read(first)
    assert len(calls) == 2 and result["risk_level"] == "normal"
    assert (result["out_of_scope_kind"], result["intent"]) == ("other_family", "record")


@pytest.mark.parametrize("field", ["risk_level", "urgency"])
def test_one_urgent_item_is_reviewed_once_even_when_the_whole_is_normal(field):
    first = dict(NORMAL, items=[dict(NORMAL, work_type="inquiry", quote=BODY, **{field: "urgent"})])
    result, calls = read(first)
    assert len(calls) == 2 and sv.harm_reviewed(result)
    assert result["items"][0][field] == "normal"
    first["items"][0]["risk_category"] = "privacy_leak"
    result, calls = read(first)
    assert result == first and len(calls) == 1


@pytest.mark.parametrize("answer,level", [(False, "normal"), (True, "urgent"), (None, "urgent")])
def test_a_quote_that_would_raise_an_uncertain_answer_uses_the_same_review(answer, level):
    first = dict(NORMAL, risk_level="uncertain", harm_quote=BODY)
    result, calls = read(first, answer)
    assert len(calls) == 2 and result["risk_level"] == level
    assert (result["urgency"] == "urgent") == (level == "urgent")


def test_hidden_harm_is_never_lowered_by_an_incomplete_review():
    result, calls = read(URGENT, fresh=None)
    assert result == URGENT and len(calls) == 1


@pytest.mark.parametrize("answer,urgency", [(False, "normal"), (True, "urgent"),
                                          (None, "urgent"), (TimeoutError("[TEST]"), "urgent")])
def test_urgent_medication_asks_the_whole_current_text_once(answer, urgency):
    body = "[TEST] 어제 난 상처에 정해 둔 약만 발라 주세요."
    result, calls = read(dict(urgency="urgent"), answer, kind="medication", body=body)
    assert result["urgency"] == urgency and len(calls) == 2
    assert calls[1][1]["lines"] == [body]
    assert "통상적인 투약 부탁" in calls[1][0]


@pytest.mark.parametrize("kind", ["inquiry", "complaint", "consultation", "medication"])
def test_normal_messages_keep_their_call_count(kind):
    result, calls = read(NORMAL, kind=kind, body="[TEST] 내일 준비물은요?")
    assert result == NORMAL and len(calls) == 1
