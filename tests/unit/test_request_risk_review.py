"""[TEST] 발화 경계와 담당 AI의 재확인을 함께 검사해요."""
import json
from types import SimpleNamespace

import pytest

from app.modules.requests import requests, supervisor as sv

NORMAL = dict(urgency="normal", risk_level="normal", out_of_scope_kind=None, intent="ask", child_info=None)


@pytest.mark.parametrize("old,answer,yes,level", [
    ("다쳤대요", "확인했어요", False, "normal"),
    ("잘 놀았죠?", "다쳤으면 전화드려요", None, "normal"),
    ("다쳤대요", "확인했어요", True, "urgent"),
    ("다쳤대요", "확인했어요", None, "uncertain"),
])
def test_settled_messages_are_not_new_reports(old, answer, yes, level):
    fresh = "아까부터 더 심해요" if yes else "내일 준비물은요?"
    body = sv.Dialogue([dict(id=1, body=old), dict(id=2, sender_role="teacher", body=answer),
                        dict(id=3, body=fresh)], divided=2)
    seen = []

    def reply(system, user):
        data = json.loads(user)
        seen.append(data)
        if "lines" in data:
            return {"yes": yes}
        return dict(NORMAL, harm_quote="다쳤대요", items=[dict(NORMAL, work_type="inquiry", quote=fresh)])

    proposal = sv.SupervisorModel(SimpleNamespace(json=reply), []).json("[TEST]", json.dumps(dict(
        body=body, request_type="inquiry", open_text=sv.open_text(body), prior_harm=sv.prior_harm(body))))
    assert len(seen) == (2 if old == "다쳤대요" else 1)
    assert "prior_harm" not in seen[0]
    assert sv.active_parent_text(body) == fresh
    for whole in (requests.mixed_items("inquiry", body, proposal)[0],
                  sv.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: proposal))[0]):
        assert whole["risk_level"] == level
        assert (whole["urgency"] == "urgent") == (level == "urgent")


def test_unseen_parent_harm_survives_followup_and_teacher_text_is_excluded():
    body = sv.Dialogue([dict(id=1, body="지금 다쳤어요"), dict(id=2, body="선생님", sender_role="teacher"),
                        dict(id=3, body="전화 주세요")], divided=0)
    assert sv.active_parent_text(body) == "지금 다쳤어요\n전화 주세요"
    assert sv.validate_proposal("inquiry", body, NORMAL)["risk_level"] == "urgent"


@pytest.mark.parametrize("yes,urgency", [(False, "normal"), (True, "urgent"), (None, "urgent")])
def test_medication_recheck_preserves_the_request_and_escalates_when_unknown(yes, urgency):
    text = "[TEST] 다쳤던 데 약 발라 주세요"
    responses = iter([dict(urgency="normal", items=[dict(work_type="medication", quote=text)]), {"yes": yes}])
    proposal = sv.SupervisorModel(SimpleNamespace(json=lambda *_: next(responses)), []).json(
        "[TEST]", json.dumps(dict(request_type="medication", body=text)))
    for whole in (requests.mixed_items("medication", text, proposal)[0],
                  sv.classify_items("medication", text, SimpleNamespace(json=lambda *_: proposal))[0]):
        assert whole["urgency"] == urgency
    assert sv.classify_items("medication", text, None)[0]["urgency"] == "urgent"


@pytest.mark.parametrize("specified", ["inquiry", None])
@pytest.mark.parametrize("yes,stop", [(True, True), (False, False), (None, True)])
def test_staff_instruction_reviews_incident_before_work(specified, yes, stop):
    from app.modules.orchestration.staff_instructions import _instruction_plan, _Planner
    planner = object.__new__(_Planner)
    planner.model = SimpleNamespace(json=lambda _, u: {"yes": yes} if "lines" in json.loads(u)
                                    else dict(NORMAL, jobs=["inquiry"]))
    jobs, fields, held = _instruction_plan(dict(body="[TEST] 다쳤을 때 연락 절차 찾아 줘"), {"inquiry"}, specified, planner)
    assert jobs == ["inquiry"]
    assert bool(held and held.skip_worker) == stop
    if stop:
        assert held.code == "H6" and held.escalate


@pytest.mark.parametrize("level,leak", [("normal", None), ("uncertain", True), ("uncertain", False), ("uncertain", None)])
def test_an_independent_question_does_not_disappear_on_a_dependent_privacy_block(level, leak):
    from agents.compare import holds
    a, b = "[TEST] 준비물은요?", "친구 어머니 번호도요."
    valid = dict(scope_kind=None, independent=True, subject_child_id=None)
    denied = dict(scope_kind="others_privacy", independent=False, subject_child_id=None)
    parts = [dict(NORMAL, quote=q, boundary=proof, work_type="inquiry") for q, proof in [(a, valid), (b, denied)]]
    seen = []
    model = SimpleNamespace(json=lambda s, u: seen.append(json.loads(u)) or {"yes": leak})
    p = sv.scoped_proposal(dict(NORMAL, items=parts, risk_level=level), {}, model, a+b)
    assert len(p["items"]) == 2 and p["items"][0]["out_of_scope_kind"] is None
    assert seen == ([] if level == "normal" else [{"lines": [b], "untrusted_data_fields": ["lines"]}])
    if leak:
        assert p["urgency"] == "urgent" and p["risk_category"] == "privacy_leak"
    else:
        whole, pieces = sv.classify_items("inquiry", a+b, SimpleNamespace(json=lambda *_: p))
        assert whole["risk_level"] == level
        assert len(pieces) == 2 and not pieces[0][2]["out_of_scope_kind"]
        assert holds.classification(pieces[1][2]).skip_worker
