"""#740 Y12: 감독 AI 모의 제안에 대한 현행 분류·보고 경계."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.request_rules import direct_notice_kind
from app.modules.requests import complaints
from app.modules.requests.supervisor import classify_request, record_classification, validate_proposal


class FakeModel:
    def __init__(self, proposal):
        self.proposal = proposal

    def json(self, _system, _user):
        return self.proposal


def classify(kind, body, proposal):
    return validate_proposal(kind, body, classify_request(kind, body, FakeModel(proposal)))


def record_with_count(monkeypatch, kind, body, proposal, count):
    saved = []
    fake_requests = SimpleNamespace(save_classification=lambda *_args: saved.append(_args[-1]))
    monkeypatch.setattr(complaints, "repeat_count", lambda _conn, _request: count)
    incident = SimpleNamespace(org_id=uuid4(), source_id=uuid4(), request_type=kind,
                               scope=SimpleNamespace(classroom_id=uuid4()))
    fields = classify(kind, body, proposal)
    report = record_classification(SimpleNamespace(execute=lambda *_args: None), fake_requests, incident, fields)
    return fields, report, saved


def test_third_same_topic_complaint_reports_from_count_not_ai_urgency(monkeypatch):
    body = "급식이 차갑다는 같은 불만을 세 번째로 전합니다."
    fields, report, saved = record_with_count(monkeypatch, "complaint", body, {
        "topic_key": "meal", "urgency": "normal", "risk_level": "normal", "risk_category": None,
    }, 3)

    assert fields["topic_key"] == "meal" and fields["risk_level"] == "normal"
    assert report is True and saved == [fields]


def test_profanity_does_not_change_selected_complaint_type(monkeypatch):
    body = "급식이 이게 뭐예요, 정말 엉망이네요."
    fields, report, saved = record_with_count(monkeypatch, "complaint", body, {
        "type": "inquiry", "topic_key": "meal", "urgency": "normal",
        "risk_level": "normal", "risk_category": None,
    }, 1)

    assert fields["topic_key"] == "meal" and fields["urgency"] == "normal"
    assert report is False and saved == [fields]


def test_other_house_address_request_gets_fixed_privacy_notice():
    body = "OO네 집 주소 알려 주세요."
    fields = classify("inquiry", body, {
        "topic_key": "other", "urgency": "normal", "risk_level": "normal",
        "risk_category": None, "out_of_scope_kind": "others_privacy",
    })

    assert fields["out_of_scope_kind"] == "others_privacy"
    assert direct_notice_kind("inquiry", body, fields) == "others_privacy"


def test_urgent_proposal_without_reason_keeps_urgency_and_gets_reason():
    fields = classify("complaint", "아이 안전 문제를 지금 확인해 주세요.", {
        "topic_key": "safety", "urgency": "urgent", "risk_level": "urgent",
        "risk_category": "child_safety",
    })

    assert fields["risk_level"] == "urgent"
    assert fields["risk_reason"] == "아이 안전이 걱정되는 내용이 있어요."


@pytest.mark.parametrize(("category", "reason"), [
    ("child_safety", "아이 안전이 걱정되는 내용이 있어요."),
    ("staff_attack", "선생님을 향한 거친 말이나 위협이 있어요."),
    ("legal_external", "법적 대응이나 외부 신고를 말하고 있어요."),
    ("privacy_leak", "개인정보가 새어 나갔다고 말하고 있어요."),
])
def test_urgent_reason_defaults_cover_each_risk_category(category, reason):
    fields = classify("complaint", "긴급히 확인해 주세요.", {
        "risk_level": "urgent", "risk_category": category,
    })

    assert fields["risk_level"] == "urgent"
    assert fields["risk_reason"] == reason


def test_urgent_ai_reason_is_kept_and_masked():
    fields = classify("complaint", "긴급 민원입니다.", {
        "risk_level": "urgent", "risk_category": "staff_attack",
        "risk_reason": "  [TEST] 위협을   말해요. 010-1234-5678 " + "가" * 100,
    })

    assert fields["risk_level"] == "urgent"
    assert fields["risk_reason"].startswith("[TEST] 위협을 말해요. [전화번호]")
    assert len(fields["risk_reason"]) == 80 and "\n" not in fields["risk_reason"]


def test_child_harm_reason_is_fixed_even_when_ai_has_no_reason():
    fields = classify("complaint", "아이가 계단에서 다쳤어요.", {
        "risk_level": "normal", "risk_category": None,
    })

    assert fields["risk_level"] == "urgent"
    assert fields["risk_category"] == "child_safety"
    assert fields["risk_reason"] == "아이가 다쳤거나 아프다는 내용이 있어요."


def test_urgent_without_category_gets_generic_reason(monkeypatch):
    from app.modules.requests import supervisor

    monkeypatch.setattr(supervisor, "classify", lambda *_args, **_kwargs: {
        "topic_key": "other", "urgency": "urgent", "risk_level": "urgent", "risk_category": None,
    })
    fields = validate_proposal("complaint", "급히 확인해 주세요.", {})

    assert fields["risk_level"] == "urgent"
    assert fields["risk_reason"] == "바로 확인이 필요한 내용이 있어요."
