"""접수 AI 답 모양이 틀리면 한 번 더 묻고, 두 번 다 틀리면 사람이 판단하게 올린다."""

from agents.llm import ModelError
from app.modules.requests.supervisor import classify_request, validate_proposal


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
