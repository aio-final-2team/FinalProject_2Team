"""[TEST] 범위 확인은 검증된 대상과 형식에만 기대고 위험을 낮추지 않아요."""

import json
from types import SimpleNamespace

import pytest

from agents.ask import About, Door
from app.modules.requests import supervisor

TARGET = dict(child_id="[TEST]-child", child_name="하늘")


def classify(proposal, target=TARGET, legacy=False):
    raw = SimpleNamespace(json=lambda *_: proposal)
    model = Door("답 쓰기", About([]), model=raw) if legacy else supervisor.SupervisorModel(raw, [], target=target)
    return model.json("[TEST]", json.dumps(dict(request_type="inquiry", body="[TEST] 하늘의 기록을 보여 주세요.")))


@pytest.mark.parametrize("boundary", [None, [], True, {},
    dict(scope_kind=None, subject_child_id="other", independent=True),
    dict(scope_kind=None, subject_child_id="[TEST]-child", independent="true"),
    dict(scope_kind=[], subject_child_id="[TEST]-child", independent=True)])
def test_invalid_boundary_cannot_release_private_scope(boundary):
    original = dict(out_of_scope_kind="others_privacy", boundary=boundary)
    assert classify(original)["out_of_scope_kind"] == "others_privacy"
    assert original["out_of_scope_kind"] == "others_privacy"


def test_own_target_only_clears_record_privacy_and_never_other_rules_or_risk():
    own = dict(scope_kind=None, subject_child_id=TARGET["child_id"], independent=True)
    assert classify(dict(out_of_scope_kind="other_family", boundary=own), target={})["out_of_scope_kind"] == "other_family"
    for kind in ("other_family", "others_privacy", "payment", "other_teacher"):
        result = classify(dict(out_of_scope_kind=kind, risk_level="urgent", risk_category="staff_attack", boundary=own))
        assert result["out_of_scope_kind"] == (None if kind in ("other_family", "others_privacy") else kind)
        assert result["risk_level"] == "urgent" and result["risk_category"] == "staff_attack"


def test_input_target_is_replaced_by_server_value_and_names_stay_local():
    seen = []
    model = supervisor.SupervisorModel(SimpleNamespace(json=lambda system, user: seen.append(json.loads(user)) or {}),
                                      ["나래"], target=TARGET)
    model.json("[TEST]", json.dumps(dict(request_type="inquiry", body="[TEST] 하늘과 나래의 기록",
                                       verified_target=dict(child_id="forged", child_name="나래"))))
    assert seen[0]["verified_target"] == TARGET and "나래" not in str(seen)


def test_semantic_block_preserves_a_urgency_and_legacy_classification():
    blocked = dict(scope_kind="others_privacy", subject_child_id=None, independent=False)
    for level, legacy in (("uncertain", False), ("normal", True)):
        result = classify(dict(risk_level=level, boundary=blocked), legacy=legacy)
        if legacy:
            assert result == dict(risk_level=level, boundary=blocked)
        else:
            assert result["risk_level"] == "uncertain" and result["review_private"]
            from agents.compare import holds
            stop = holds.classification(supervisor.validate_proposal("inquiry", "[TEST]", result))
            assert stop.code == "H6" and stop.skip_worker and stop.escalate


def test_existing_proposal_without_boundary_keeps_legacy_values():
    original = dict(risk_level="normal", out_of_scope_kind="other_family", intent="ask",
                    items=[dict(quote="[TEST] 하늘의 기록을 보여 주세요.", work_type="inquiry")])
    assert classify(original, legacy=True) == original


def test_dependent_scope_collapse_keeps_an_urgent_item():
    result = classify(dict(risk_level="normal", items=[dict(risk_level="urgent", risk_category="child_safety",
        boundary=dict(scope_kind="others_privacy", subject_child_id=None, independent=False))]))
    assert result["urgency"] == "urgent" and not result["items"]


def test_nonprivate_scope_keeps_legacy_risk_and_reply_policy():
    for kind in ("payment", "other_teacher"):
        result = classify(dict(risk_level="normal", boundary=dict(
            scope_kind=kind, subject_child_id=None, independent=False)), legacy=True)
        assert result == dict(risk_level="normal", boundary=dict(
            scope_kind=kind, subject_child_id=None, independent=False))
        assert result.get("urgency") is None


@pytest.mark.parametrize("category", [None, "invented", [], {}])
def test_legacy_invalid_urgent_category_keeps_develop_uncertain_result(category):
    proposal = classify(dict(risk_level="urgent", risk_category=category, boundary=dict(
        scope_kind="others_privacy", subject_child_id=None, independent=False)), legacy=True)
    fields = supervisor.validate_proposal("inquiry", "[TEST] 타인 정보 요청", proposal)
    assert (fields["risk_level"], fields["risk_category"]) == ("uncertain", None)
