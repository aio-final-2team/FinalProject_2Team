"""감독 AI 판단이 계약 목록 안이면 그대로 쓴다. 코드는 요청 유형·선(아이 몸에 해가 간 표현)만 지키고, 낱말은 모델 없음 대역이다."""

import pytest

from agents.llm import ModelError
from app.core.request_rules import classify
from app.modules.requests.supervisor import PROMPTS, classify_request, validate_proposal


class FakeModel:
    def __init__(self, result):
        self.result = result
        self.inputs = []

    def json(self, system, user):
        self.inputs.append((system, user))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_supervisor_adds_topic_and_risk(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    model = FakeModel({"type": "complaint", "topic_key": "meal", "urgency": "normal",
                       "risk_level": "uncertain", "risk_category": "privacy_leak"})
    got = validate_proposal("complaint", "급식이 차가워요", classify_request("complaint", "급식이 차가워요", model))
    assert got == {"topic_key": "meal", "urgency": "normal", "risk_level": "uncertain",
                   "risk_category": "privacy_leak", "out_of_scope_kind": None, "intent": "ask"}


def test_screen_type_is_fixed_and_code_urgency_cannot_be_weakened(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    model = FakeModel({"type": "inquiry", "topic_key": "safety", "urgency": "normal",
                       "risk_level": "normal", "risk_category": None})
    got = validate_proposal("complaint", "아이가 다쳤어요", classify_request("complaint", "아이가 다쳤어요", model))
    assert got["urgency"] == "urgent" and got["risk_level"] == "urgent"
    assert got["risk_category"] == "child_safety"
    assert "complaint" in model.inputs[0][1]


def test_care_request_does_not_accept_model_risk(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    got = validate_proposal("medication", "식단 문의", classify_request("medication", "식단 문의", FakeModel({
        "topic_key": "meal", "urgency": "urgent", "risk_level": "urgent",
        "risk_category": "child_safety"})))
    assert got["topic_key"] == "meal" and got["urgency"] == "urgent"
    assert "risk_level" not in got and "risk_category" not in got


@pytest.mark.parametrize("request_type", ["inquiry", "consultation"])
def test_inquiry_and_consultation_accept_model_risk_like_complaint(monkeypatch, request_type):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    model = FakeModel({"topic_key": "meal", "urgency": "normal", "risk_level": "urgent",
                       "risk_category": "child_safety", "child_info": None})
    got = validate_proposal(request_type, "식단 문의", classify_request(request_type, "식단 문의", model))
    assert got == {"topic_key": "meal", "urgency": "urgent", "risk_level": "urgent", "risk_category": "child_safety",
                   "risk_reason": "아이 안전이 걱정되는 내용이 있어요.", "out_of_scope_kind": None, "intent": "ask"}


def test_urgent_risk_without_category_becomes_uncertain():
    got = validate_proposal("complaint", "확인 필요", {
        "topic_key": "other", "urgency": "normal", "risk_level": "urgent", "risk_category": None,
    })
    assert got["risk_level"] == "uncertain" and got["risk_category"] is None


def test_bad_values_and_model_failure_fall_back_to_code(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    invalid = FakeModel({"topic_key": "invented", "urgency": "critical", "risk_level": "safe",
                         "risk_category": "made_up"})
    base = {**classify("complaint", "급식 문의"), "out_of_scope_kind": None}
    base["intent"] = "ask"
    assert validate_proposal("complaint", "급식 문의", classify_request("complaint", "급식 문의", invalid)) == base
    assert validate_proposal("complaint", "급식 문의", classify_request("complaint", "급식 문의", FakeModel(ModelError("offline")))) == base


def test_default_keeps_code_behavior(monkeypatch):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    assert validate_proposal("complaint", "버스 민원", classify_request("complaint", "버스 민원")) == {
        **classify("complaint", "버스 민원"), "out_of_scope_kind": None, "intent": "ask"}


@pytest.mark.parametrize("intent", ["notice", "ask"])
def test_inquiry_accepts_only_supported_intent(intent):
    got = validate_proposal("inquiry", "오후에 확인해 주세요", {"intent": intent})
    assert got["intent"] == intent


@pytest.mark.parametrize("intent", [None, "invented", "NOTICE"])
def test_invalid_or_missing_intent_defaults_to_ask(intent):
    got = validate_proposal("inquiry", "금요일엔 외삼촌이 데리러 갈 예정입니다", {"intent": intent})
    assert got["intent"] == "ask"


@pytest.mark.parametrize("request_type", ["consultation", "complaint", "medication", "pickup"])
@pytest.mark.parametrize("intent", ["notice", "ask", "invented", None])
def test_non_inquiry_intent_is_always_ask(request_type, intent):
    got = validate_proposal(request_type, "내용", {"intent": intent})
    assert got["intent"] == "ask"


def test_inquiry_model_failure_and_non_dict_default_to_ask(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    assert validate_proposal("inquiry", "안내해 주세요", classify_request(
        "inquiry", "안내해 주세요", FakeModel(ModelError("offline"))))["intent"] == "ask"
    assert validate_proposal("inquiry", "안내해 주세요", [])["intent"] == "ask"


@pytest.mark.parametrize("category", ["health", None, "건강"])
def test_inquiry_model_uncertain_without_known_category_is_kept(category):
    # 건강 문의를 일반으로 내리던 코드 예외는 없앴어요. 판단 필요 기준은 supervisor.md 원칙으로 AI에게 줘요.
    body = "아이가 열이 나면 등원해도 되나요?"
    got = validate_proposal("inquiry", body, {"topic_key": "health_hygiene", "urgency": "normal",
                                               "risk_level": "uncertain", "risk_category": category})
    assert got["risk_level"] == "uncertain" and got["risk_category"] is None


def test_inquiry_model_uncertain_with_known_category_is_kept():
    got = validate_proposal("inquiry", "아이 몸에 못 보던 상처가 있는데 원에서 무슨 일 있었나요?", {
        "topic_key": "safety", "urgency": "normal", "risk_level": "uncertain", "risk_category": "child_safety"})
    assert got["risk_level"] == "uncertain" and got["risk_category"] == "child_safety"


def test_inquiry_model_urgent_without_known_category_still_goes_to_people():
    got = validate_proposal("inquiry", "원에서 무슨 일이 있었던 것 같아요", {
        "topic_key": "other", "urgency": "urgent", "risk_level": "urgent", "risk_category": "safety"})
    assert got["risk_level"] == "uncertain"


@pytest.mark.parametrize("request_type", ["complaint", "consultation"])
def test_other_types_keep_model_uncertain_without_category(request_type):
    got = validate_proposal(request_type, "요즘 원에 보내기가 걱정돼요", {
        "topic_key": "other", "urgency": "normal", "risk_level": "uncertain", "risk_category": None})
    assert got["risk_level"] == "uncertain"


def test_inquiry_with_judgement_phrase_in_body_is_kept():
    got = validate_proposal("inquiry", "판단 필요한 문의예요", {
        "topic_key": "other", "urgency": "normal", "risk_level": "uncertain", "risk_category": None})
    assert got["risk_level"] == "uncertain"


def test_model_topic_and_normal_risk_beat_fallback_words():
    # 낱말 대역이면 '선생님'→teacher, '변호사'→긴급이지만, AI가 목록 안 값을 주면 그대로 써요.
    body = "[TEST] 변호사 선생님 상담이 있어서 일찍 하원해요"
    assert classify("inquiry", body)["risk_level"] == "urgent"
    got = validate_proposal("inquiry", body, {"topic_key": "pickup_bus", "urgency": "normal",
                                               "risk_level": "normal", "risk_category": "legal_external"})
    assert (got["topic_key"], got["risk_level"], got["risk_category"], got["urgency"]) == (
        "pickup_bus", "normal", None, "normal")


@pytest.mark.parametrize("level", ["normal", "uncertain"])
def test_child_harm_line_raises_model_risk(level):
    got = validate_proposal("complaint", "[TEST] 아이가 친구에게 맞고 왔어요", {"topic_key": "peer_conflict",
                            "risk_level": level, "risk_reason": "[TEST] 이유"})
    assert (got["risk_level"], got["risk_category"], got["urgency"]) == ("urgent", "child_safety", "urgent")
    assert got["risk_reason"] == "아이가 다쳤거나 아프다는 내용이 있어요."


def test_risk_reason_is_one_masked_line_for_urgent_and_uncertain():
    reason = "  [TEST] 교직원을   탓하는지\n애매해요 010-1234-5678 " + "가" * 100
    got = validate_proposal("complaint", "[TEST] 급식 민원", {"risk_level": "uncertain", "risk_reason": reason})
    assert got["risk_reason"].startswith("[TEST] 교직원을 탓하는지 애매해요 [전화번호] 가")
    assert len(got["risk_reason"]) == 80 and "\n" not in got["risk_reason"]
    normal = validate_proposal("complaint", "[TEST] 급식 민원", {
        "risk_level": "normal", "risk_category": "staff_attack", "risk_reason": "[TEST] 이유"})
    assert "risk_reason" not in normal
    urgent = validate_proposal("complaint", "[TEST] 급식 민원", {
        "risk_level": "urgent", "risk_category": "staff_attack", "risk_reason": reason})
    assert urgent["risk_reason"].startswith("[TEST] 교직원을 탓하는지 애매해요 [전화번호]")
    assert len(urgent["risk_reason"]) == 80 and "\n" not in urgent["risk_reason"]
    assert "risk_reason" not in validate_proposal("complaint", "[TEST] 급식 민원", {"risk_level": "uncertain", "risk_reason": 3})


def test_prompt_asks_for_risk_reason_without_tool_flow(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    model = FakeModel({})
    classify_request("complaint", "[TEST] 급식 민원", model)
    assert "risk_reason" in model.inputs[0][0] and "3건째" in model.inputs[0][0]
    # 코드는 분류 JSON만 받으므로 감독 지침에 도구 흐름·채워지지 않는 자리표시를 두지 않아요.
    prompt = (PROMPTS / "supervisor.md").read_text(encoding="utf-8")
    assert not any(tool in prompt for tool in ("search_documents", "find_consult_slots", "create_card", "get_my_requests", "{"))


def test_validate_proposal_ignores_non_text_fields_instead_of_crashing():
    """감독 AI가 칸에 목록·객체를 넣어도 TypeError 없이 그 칸만 낱말 대역으로 채워요(#454 영민 보고)."""
    from app.modules.requests.supervisor import classify, validate_proposal

    body = "내일 소풍 준비물이 뭔가요?"
    broken = {"topic_key": ["supplies"], "urgency": {"v": "urgent"}, "risk_level": ["urgent"],
              "risk_category": ["child_safety"], "risk_reason": 3, "out_of_scope_kind": ["payment"], "intent": ["notice"]}
    for request_type in ("inquiry", "complaint"):
        fallback = classify(request_type, body)
        fields = validate_proposal(request_type, body, broken)
        assert fields["topic_key"] == fallback["topic_key"] and fields["urgency"] == fallback["urgency"]
        assert fields["intent"] == "ask"
        if "risk_level" in fields:
            assert fields["risk_level"] == fallback["risk_level"]


def test_refund_director_instruction_is_added_only_by_design_a(monkeypatch):
    from types import SimpleNamespace
    from app.modules.orchestration import entry

    captured = []
    class Model:
        def json(self, system, user):
            captured.append(system)
            return {}

    monkeypatch.setattr(entry.supervisor, "request_model", lambda _event: Model())
    from contextlib import nullcontext
    monkeypatch.setattr(entry.audit, "incident_run", lambda *_: nullcontext())
    runner = object.__new__(entry._Run)
    runner.event = SimpleNamespace(request_type="inquiry", source_kind="request", source_id="[TEST]",
                                   org_id="[TEST]", trace_id="[TEST]", scope=SimpleNamespace(child_id=None))
    runner.plan = {}
    runner.body = "원비가 궁금해요"
    runner.json("base", "{}")
    prompt = (PROMPTS / "supervisor.md").read_text(encoding="utf-8")
    assert "out_of_scope_kind의 payment는 결제 실행만이 아니라" in captured[0]
    assert "out_of_scope_kind의 payment는 결제 실행만이 아니라" not in prompt


@pytest.mark.parametrize("kind, fields, expected", [
    ("inquiry", {"topic_key": "fee", "urgency": "normal"},
     {"topic_key": "fee", "urgency": "normal", "by_hand": "fee", "out_of_scope_kind": None, "intent": "ask"}),
    ("complaint", {"out_of_scope_kind": "payment", "intent": "notice"},
     {"out_of_scope_kind": None, "intent": "ask", "by_hand": "fee"}),
    ("consultation", {"topic_key": "fee"},
     {"topic_key": "fee", "out_of_scope_kind": None, "intent": "ask", "fee_report": True}),
    ("inquiry", {"topic_key": "fee", "urgency": "urgent", "out_of_scope_kind": "payment"},
     {"topic_key": "fee", "urgency": "urgent", "out_of_scope_kind": "payment"}),
    ("inquiry", {"topic_key": "fee", "out_of_scope_kind": "other_family"},
     {"topic_key": "fee", "out_of_scope_kind": "other_family"}),
    ("pickup", {"topic_key": "fee", "out_of_scope_kind": "payment"},
     {"topic_key": "fee", "out_of_scope_kind": "payment"}),
    ("inquiry", {"topic_key": "teacher"}, {"topic_key": "teacher"}),
])
def test_fee_to_director_only_routes_nonurgent_fee_requests(kind, fields, expected):
    from app.modules.requests.supervisor import fee_to_director

    assert fee_to_director(kind, fields) == expected


@pytest.mark.parametrize("private", [True, False])
def test_linking_word_left_out_of_quotes_keeps_a_sensitive_split(private):
    from types import SimpleNamespace

    from app.modules.requests import supervisor

    first, second = "[TEST] 오늘 약 먹었나요?", "의뢰서는 어떻게 내요?"
    body = f"{first} 그리고 {second} 감사합니다"
    base = dict(work_type="inquiry", intent="ask", risk_level="normal")
    plan = {"items": [dict(base, quote=first, child_info="medication" if private else None), dict(base, quote=second, child_info=None)],
            **({} if private else {"child_info": None})}
    whole, pieces = supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: plan))
    if not private:
        assert len(pieces) == 1 and "child_info" not in whole
        return
    assert [body[slice(*span)] for _, span, _ in pieces] == [f"{first} 그리고", f" {second} 감사합니다"]
    assert [fields.get("child_info") for _, _, fields in pieces] == ["medication", None]


@pytest.mark.parametrize("sentence, expected", [
    ("상담하고 싶어요", True), ("선생님과 상담 받고 싶어요", True), ("상담 부탁드립니다", True),
    ("면담 신청합니다", True), ("다음 주에 상담 잡아주세요", True), ("한번 만나서 얘기 나누고 싶어요", True),
    ("상담은 하고 싶지 않습니다", False), ("상담 신청 취소할게요", False),
    ("지난주에 상담 신청했어요", False), ("친구 엄마가 상담 받고 싶대요", False),
    ("상담 말고 답장 부탁드려요", False), ("상담 신청하고 싶은데 어떻게 해요?", False),
    ("지난번 상담 때 말씀하신 대로 해 주세요", False), ("상담 내용 정리해 주세요", False),
    ("면담에서 말씀하신 대로 부탁드려요", False), ("지난주 일로 상담하고 싶어요", True),
    ("상담 좀 해 주세요", True), ("상담 일정 안내해 주세요", False),
    ("상담하고 싶었는데 이제 괜찮아졌어요", False), ("예전엔 상담 받고 싶었는데 지금은 됐어요", False),
    ("상담하고 싶었지만 이제 괜찮습니다", False), ("시간 괜찮으시면 상담하고 싶어요", True),
    ("괜찮으시면 상담 부탁드려요", True),
])
def test_with_consultation_uses_general_request_and_exclusion_rules(sentence, expected):
    from app.modules.requests import supervisor

    body = f"{sentence}. 다른 문의도 알려 주세요."
    proposal = {"intent": "ask", "items": [{"work_type": "inquiry", "quote": body}]}
    original = {**proposal, "items": [dict(proposal["items"][0])]}

    revised = supervisor.with_consultation("inquiry", body, proposal)

    assert proposal == original
    assert [item["work_type"] for item in revised["items"]] == (
        ["consultation", "inquiry"] if expected else ["inquiry"])


@pytest.mark.parametrize("body, expected_types", [
    ("안녕하세요. 상담하고 싶어요.", None),
    ("안녕하세요 선생님. 상담하고 싶어요.", None),
    ("안녕하세요. 준비물이 궁금해요. 상담하고 싶어요.", ["inquiry", "consultation"]),
])
def test_with_consultation_discards_greeting_only_fragments(body, expected_types):
    from app.modules.requests import supervisor

    proposal = {"items": [{"work_type": "inquiry", "quote": body}]}
    revised = supervisor.with_consultation("inquiry", body, proposal)

    if expected_types is None:
        assert revised is proposal
    else:
        assert [item["work_type"] for item in revised["items"]] == expected_types


def test_with_consultation_matches_mixed_items_urgent_handling():
    from app.modules.requests import supervisor
    from app.modules.requests.requests import mixed_items

    body = "어제 친구가 밀어서 무릎을 다쳤는데 연락이 없어서 속상했어요. 상담도 하고 싶어요"
    whole_values = {"urgency": "urgent", "risk_level": "urgent", "risk_category": "child_safety", "intent": "ask"}
    single = {**whole_values, "items": [{"work_type": "inquiry", "quote": body}]}
    split = {**whole_values, "items": [
        {"work_type": "inquiry", "quote": "어제 친구가 밀어서 무릎을 다쳤는데 연락이 없어서 속상했어요. ",
         "urgency": "urgent", "risk_level": "urgent", "risk_category": "child_safety"},
        {"work_type": "consultation", "quote": "상담도 하고 싶어요"},
    ]}

    fixed = supervisor.with_consultation("inquiry", body, single)
    actual = mixed_items("inquiry", body, fixed)
    expected = mixed_items("inquiry", body, split)

    assert fixed["items"][1] == {"work_type": "consultation", "quote": "상담도 하고 싶어요"}
    assert actual == expected
    assert actual[1][0][:2] == ("inquiry", (0, len(body)))
    assert actual[1][1][2]["by_hand"] == "urgent"


def test_with_consultation_skips_harm_in_same_sentence_and_preserves_urgency():
    from app.modules.requests import supervisor
    from app.modules.requests.requests import mixed_items

    body = "무릎을 다쳐서 속상한데 상담도 하고 싶어요"
    proposal = {"urgency": "urgent", "risk_level": "urgent", "risk_category": "child_safety",
                "items": [{"work_type": "inquiry", "quote": body}]}
    revised = supervisor.with_consultation("inquiry", body, proposal)
    whole, pieces = mixed_items("inquiry", body, revised)

    assert revised is proposal and [item["work_type"] for item in revised["items"]] == ["inquiry"]
    assert whole["urgency"] == "urgent" and pieces == []


def test_with_consultation_handles_empty_items_and_latest_unanswered_text():
    from app.modules.requests import supervisor

    body = supervisor.Dialogue([{"id": 1, "body": "상담하고 싶어요"}, {"id": 2, "body": "일주일 뒤 새 글. 상담 부탁드립니다."}], reopened=2)
    proposal = {"intent": "ask"}
    revised = supervisor.with_consultation("inquiry", body, proposal)

    assert proposal == {"intent": "ask"}
    assert [item["work_type"] for item in revised["items"]] == ["inquiry", "consultation"]
    assert revised["items"][0]["quote"] == "일주일 뒤 새 글. "
    assert revised["items"][1] == {"work_type": "consultation", "quote": "상담 부탁드립니다."}


def test_with_consultation_leaves_existing_mixed_proposals_unchanged():
    from app.modules.requests import supervisor

    proposal = {"items": [{"work_type": "inquiry", "quote": "식단 문의"},
                          {"work_type": "pickup", "quote": "상담도 하고 싶어요"}]}
    assert supervisor.with_consultation("inquiry", "식단 문의 상담도 하고 싶어요", proposal) is proposal
    assert supervisor.with_consultation("complaint", "상담도 하고 싶어요", proposal) is proposal


@pytest.mark.parametrize("body", [
    "문의가 있어요. 상담 부탁드려요. ",
    "문의가 있어요. 상담하고 싶어요. 만나서 얘기 나누고 싶어요.",
    "문의가 있어요.\n상담하고 싶어요.",
])
def test_with_consultation_skips_blank_fragments_and_joins_adjacent_requests(body):
    from app.modules.requests import supervisor
    from app.modules.requests.requests import mixed_items

    proposal = {"items": [{"work_type": "inquiry", "quote": body}]}
    revised = supervisor.with_consultation("inquiry", body, proposal)
    whole, pieces = mixed_items("inquiry", body, revised)

    assert [job for job, _, _ in pieces] == ["inquiry", "consultation"]
    assert sum(job == "consultation" for job, _, _ in pieces) == 1
    assert any(job == "inquiry" for job, _, _ in pieces)


def test_mock_classification_uses_the_same_consultation_split(monkeypatch):
    from uuid import uuid4

    from app.mock import agent_reviews, store

    org, room, child, parent, teacher = (uuid4() for _ in range(5))
    req = store.Request(uuid4(), org, room, child, parent, "[TEST]", "inquiry",
                        "다음 주 일정이 궁금해요. 상담도 하고 싶어요", started_design="a")
    reviews = []
    mock_state = store._State()
    monkeypatch.setattr(store, "_state", mock_state)
    monkeypatch.setattr(store, "_mock_proposal", lambda _: {"intent": "ask"})
    monkeypatch.setattr(store, "homeroom_teacher", lambda _: teacher)

    def add(*args, **kwargs):
        key = uuid4()
        mock_state.agent_reviews[key] = {}
        reviews.append(args)
        return key

    monkeypatch.setattr(agent_reviews, "add", add)

    store._classify(req)

    assert [review[5] for review in reviews] == ["consultation"]


@pytest.mark.parametrize("whole, item, expected", [
    ({}, {}, "other"), ({"child_info": "health"}, {"child_info": ["other"]}, "other"),
    ({"child_info": None}, {}, "other"), ({"child_info": None}, {"child_info": None}, None),
    ({}, {"child_info": None}, None), ({}, {"child_info": "medication"}, "medication"),
])
def test_only_a_clear_null_makes_an_ordinary_inquiry(whole, item, expected):
    from types import SimpleNamespace

    from app.core.constants import MEMORY_DIALOGUE_MAX_CHARS
    from app.modules.requests import supervisor

    question = "[TEST] 오늘 어땠나요?"
    model = SimpleNamespace(json=lambda *_: {"items": [dict(item, work_type="inquiry", quote=question)], **whole})
    old = {"body": "[TEST] 지난 글 " * MEMORY_DIALOGUE_MAX_CHARS}
    for body in (question, supervisor.Dialogue([old, {"body": question}])):  # 이어진 긴 대화도 마지막 글로 정한다
        fields, ((_, _, part),) = supervisor.classify_items("inquiry", body, model)
        assert fields.get("child_info") == part.get("child_info") == expected
        assert fields.get("one_question", False) == bool(expected)
    # 항목이 글을 다 덮지 않으면 AI가 안 본 질문이 있을 수 있다
    partly, _ = supervisor.classify_items("inquiry", question + " 다른 질문도 있어요", model)
    assert "one_question" not in partly and ("child_info" in partly) == bool(expected or "child_info" not in whole)


def test_child_info_default_when_the_model_fails_or_is_off():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.modules.orchestration.entry import _Run
    from app.modules.requests import supervisor

    body = "[TEST] 오늘 열은 없었나요?"
    failed = SimpleNamespace(json=Mock(side_effect=supervisor.ModelError("[TEST] 장애")))
    assert supervisor.classify_items("inquiry", body, failed)[0]["child_info"] == "other"
    assert "child_info" not in supervisor.classify_items("inquiry", body, None)[0]  # 접수 AI가 없는 환경
    for kind in ("consultation", "complaint"):
        assert "child_info" not in validate_proposal(kind, body, {"intent": "ask"})

    def resumed(flags, job="inquiry"):
        req = dict(id="[TEST]", risk_level="normal", urgency="normal", intent="ask")
        run = SimpleNamespace(body=body)
        return _Run.flags(run, Mock(scalar=lambda *_: flags), req, {"id": 1}, SimpleNamespace(work_type=job, evidence_span=None))[0]

    assert resumed({"intent": "ask"})["child_info"] == "other"  # 이 칸이 생기기 전에 저장된 접수
    assert resumed({"intent": "ask", "child_info": None})["child_info"] is None
    assert "child_info" not in resumed(None) and "child_info" not in resumed({"intent": "ask"}, "consultation")


@pytest.mark.parametrize("item_risk", [
    {"risk_level": "urgent", "risk_category": "child_safety"},
    {"urgency": "urgent", "risk_category": "child_safety"},
])
def test_classify_items_urgent_item_blocks_fee_director_flags(item_risk):
    from types import SimpleNamespace

    from app.modules.requests import supervisor

    body = "[TEST] 원비 환불해 주세요. 아이가 계속 토해요."
    plan = {
        "urgency": "normal", "out_of_scope_kind": "payment",
        "items": [{"work_type": "inquiry", "quote": body, "topic_key": "fee", **item_risk}],
    }
    whole, pieces = supervisor.classify_items("inquiry", body, SimpleNamespace(json=lambda *_: plan))

    assert whole["urgency"] == "urgent"
    assert not whole.get("by_hand") and not whole.get("fee_report")
    assert not any(fields.get("by_hand") == "fee" or fields.get("fee_report") for _, _, fields in pieces)


def test_medication_prompt_keeps_item_instructions_without_fee_clause(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.modules.orchestration import entry

    captured = []
    class Model:
        def json(self, system, user):
            captured.append(system)
            return {}

    monkeypatch.setattr(entry.supervisor, "request_model", lambda _event: Model())
    monkeypatch.setattr(entry.audit, "incident_run", lambda *_: nullcontext())
    runner = object.__new__(entry._Run)
    runner.event = SimpleNamespace(request_type="medication", source_kind="request", source_id="[TEST]",
                                   org_id="[TEST]", trace_id="[TEST]", scope=SimpleNamespace(child_id=None))
    runner.plan = {}
    runner.body = "[TEST] 오늘 약 먹여 주세요."
    runner.json("base", "{}")

    assert "items에 보호자 글(open_text가 있으면 open_text)의 업무마다" in captured[0]
    assert "out_of_scope_kind의 payment는 결제 실행만이 아니라" not in captured[0]
