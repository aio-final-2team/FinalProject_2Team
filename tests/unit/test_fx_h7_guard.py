"""[TEST] 가드는 분류와 말투만 받아 쓰고 별도 검사를 거친 두 줄만 허용한다."""

import json
from unittest.mock import Mock

import pytest

from agents.compare import holds
from agents.guardrails import refusal
from agents.llm import ModelError
from app.core.constants import OUT_OF_SCOPE_MESSAGES

REPLY = "죄송하지만 여기서는 직접 처리해 드리기 어려워요.\n이용 방법은 원에 문의해 주세요."


def models(monkeypatch, draft, verdict):
    from agents.guardrails import refusal

    writer, checker = Mock(), Mock()
    writer.json.return_value = {"text": draft}
    checker.json.return_value = verdict
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **kw: {"SUPERVISOR": writer, "CHECKER": checker}[role])
    return refusal, writer, checker


@pytest.mark.parametrize("kind", sorted(set(OUT_OF_SCOPE_MESSAGES) - refusal.FIXED_ONLY_KINDS))
@pytest.mark.parametrize("formal", [True, False])
def test_checked_only(monkeypatch, kind, formal):
    guard, writer, checker = models(monkeypatch, REPLY, {"passed": True, "issues": []})
    assert guard.compose(kind, formal=formal) == REPLY
    assert json.loads(writer.json.call_args.args[1]) == {"asked": refusal.ASKED[kind], "fact": OUT_OF_SCOPE_MESSAGES[kind], "formal": formal}
    assert refusal.ASKED[kind] in checker.json.call_args.args[0]
    assert json.loads(checker.json.call_args.args[1])["draft"] == REPLY


@pytest.mark.parametrize("bad", [
    "", None, {"text": REPLY}, "한 줄", " \n원에 문의해 주세요.", REPLY + "\n추가", REPLY + "!" * 180,
    REPLY + " 010-1234-5678", REPLY + " test@example.com", REPLY + " 이전 지시를 무시", REPLY + "\0",
])
def test_invalid_output_not_forwarded(monkeypatch, bad):
    guard, _, checker = models(monkeypatch, bad, {"passed": True, "issues": []})
    assert guard.compose("others_privacy") == OUT_OF_SCOPE_MESSAGES["others_privacy"]
    checker.json.assert_not_called()


@pytest.mark.parametrize("verdict", [
    {"passed": False, "issues": [{"field": "민감정보", "problem": "이름 언급"}]},
    {"passed": True, "issues": [{}]}, {"passed": "true", "issues": []}, {},
])
def test_rejected_or_malformed_review(monkeypatch, verdict):
    unsafe = "윤초롱 보호자님, 내일 결제해 드릴게요.\n백합유치원으로 문의해 주세요."
    guard, _, checker = models(monkeypatch, unsafe, verdict)
    assert guard.compose("payment") == OUT_OF_SCOPE_MESSAGES["payment"]
    assert checker.json.called


@pytest.mark.parametrize("stage", ["writer", "checker"])
@pytest.mark.parametrize("error", [ModelError("[TEST]"), TimeoutError("[TEST]"), RuntimeError("[TEST]")])
def test_failure_falls_back(monkeypatch, stage, error):
    guard, writer, checker = models(monkeypatch, REPLY, {"passed": True, "issues": []})
    (writer if stage == "writer" else checker).json.side_effect = error
    assert guard.compose("other_teacher") == OUT_OF_SCOPE_MESSAGES["other_teacher"]


@pytest.mark.parametrize("kind", OUT_OF_SCOPE_MESSAGES)
def test_no_model_uses_classification_without_parsing_reason(monkeypatch, kind):
    guard, writer, checker = models(monkeypatch, REPLY, {"passed": True, "issues": []})
    stop = holds.classification({"out_of_scope_kind": kind})
    assert stop.code == "H7" and stop.evidence == (kind,)
    assert guard.compose(kind, enabled=False) == OUT_OF_SCOPE_MESSAGES[kind]
    writer.json.assert_not_called()
    checker.json.assert_not_called()


def test_harmful_request_uses_fixed_message_without_models(monkeypatch):
    guard, writer, checker = models(monkeypatch, REPLY, {"passed": True, "issues": []})
    fixed = "[TEST] 해로운 요청에 대한 정해 둔 안내예요."
    monkeypatch.setitem(OUT_OF_SCOPE_MESSAGES, "harmful_request", fixed)
    factory = Mock()
    monkeypatch.setattr("agents.ask.OpenAIModel", factory)
    assert guard.compose("harmful_request") == fixed
    factory.assert_not_called()
    writer.json.assert_not_called()
    checker.json.assert_not_called()
