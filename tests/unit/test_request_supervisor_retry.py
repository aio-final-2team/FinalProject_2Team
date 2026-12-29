"""접수 AI 답 모양이 틀리면 한 번 더 묻고, 두 번 다 틀리면 사람이 판단하게 올린다."""

from agents.llm import ModelError
from app.modules.requests.requests import mixed_items
from app.modules.requests.supervisor import Dialogue, SupervisorModel, classify_request, new_messages, validate_proposal


class SeqModel:
    """답을 차례로 낸다. 예외면 던진다."""

    def __init__(self, *results):
        self.results, self.calls = list(results), 0

    def json(self, system, user):
        self.calls += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_format_error_asks_once_more(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    good = {"topic_key": "meal", "urgency": "normal", "risk_level": "urgent", "risk_category": "child_safety"}
    model = SeqModel(ModelError("[TEST] JSON 두 개", format=True), good)
    assert classify_request("complaint", "[TEST] 급식 민원", model) == good and model.calls == 2
    # 전송 오류는 모델 계층이 이미 다시 했다. 여기서는 더 묻지 않고 낱말 대역으로 간다
    offline = SeqModel(ModelError("[TEST] offline"), good)
    assert classify_request("complaint", "[TEST] 급식 민원", offline) == {} and offline.calls == 1


def test_two_format_errors_go_to_a_person(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")

    def twice(kind, body):
        model = SeqModel(*(ModelError("[TEST] JSON 두 개", format=True),) * 2)
        got = validate_proposal(kind, body, classify_request(kind, body, model))
        assert model.calls == 2
        return got

    for kind in ("inquiry", "consultation", "complaint"):
        got = twice(kind, "[TEST] 급식이 차가워요")
        assert got["risk_level"] == "uncertain" and got["risk_reason"].startswith("AI가 이 글을 읽지 못했어요")
    assert twice("inquiry", "[TEST] 급식이 차가워요")["child_info"] == "other"  # 못 읽은 문의는 기록을 AI에 보내지 않는다
    # 낱말 대역이 이미 긴급이면 판단 필요로 내리지 않는다
    assert twice("complaint", "[TEST] 경찰에 신고하겠어요")["risk_level"] == "urgent"
    # 위험을 보지 않는 요청은 지금처럼 낱말 대역이다
    assert "risk_level" not in twice("medication", "[TEST] 감기약 5ml 12시")


def test_single_ask_written_at_the_top_is_still_one_item(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    text = "[TEST] 시간 되실 때 전화로 아이 얘기 좀 나누고 싶어요"
    flat = {"topic_key": "other", "urgency": "normal", "risk_level": "normal", "work_type": "consultation", "quote": text}
    whole, pieces = mixed_items("inquiry", text, classify_request("inquiry", text, SeqModel(flat)))
    assert [job for job, *_ in pieces] == ["consultation"]
    # 항목을 적은 답과 종류·인용이 없는 답은 그대로 둔다
    for kept in ({**flat, "items": [{"work_type": "inquiry", "quote": text}]}, {"topic_key": "meal"}):
        assert classify_request("inquiry", text, SeqModel(kept)) == kept


def test_medication_answered_not_urgent_leaves_no_urgent_mark(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    text = "[TEST] 모기 물려서 피 났던 자리에 연고 발라 주세요"
    mark = {"urgency": "urgent", "risk_level": "urgent", "risk_category": "child_safety"}
    plan = {**mark, "topic_key": "health_hygiene", "items": [{**mark, "work_type": "medication", "quote": text}]}

    def urgency(again):
        model = SupervisorModel(SeqModel(plan, again), [], target={"child_id": "c", "child_name": "보람"})
        return mixed_items("medication", text, classify_request("medication", text, model))[0]["urgency"]

    assert urgency({"yes": False}) == "normal"
    assert urgency({"yes": True}) == "urgent" and urgency({}) == "urgent"  # 답을 못 받으면 급한 것으로 둔다


def test_ai_gets_each_new_message_apart():
    """이어 붙인 글만 주면 AI가 두 글의 부탁을 한 구절로 묶어 사이에 낀 질문을 잃는다."""
    said = [("parent", "상담 부탁드려요"), ("teacher", "네"), ("parent", "내일 준비물은\n뭐예요?"), ("parent", "화요일 2시요")]
    messages = [dict(id=i, sender_role=role, body=body) for i, (role, body) in enumerate(said, 1)]
    assert new_messages(Dialogue(messages, reread=True)) == ["상담 부탁드려요", "내일 준비물은\n뭐예요?", "화요일 2시요"]
    assert new_messages(Dialogue(messages, divided=2)) == ["내일 준비물은\n뭐예요?", "화요일 2시요"]
    assert new_messages(Dialogue(messages, divided=3)) == []  # 새 글이 하나면 open_text로 충분하다
    assert new_messages("글 하나") == []
