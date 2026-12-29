"""[TEST] 실제 이름 재확인 경로에 가짜 모델을 넣어 모름·실패 안내와 기존 차단을 확인해요."""

import pytest

from agents.llm import ModelError
from app.core.errors import ApiError
from app.modules.daily_notes.review import NameQuestion


class Reply:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, 0

    def json(self, system, user):
        self.calls += 1
        if self.error:
            raise self.error
        return {"answers": [{"no": n, "answer": value} for n, value in enumerate(self.answer, 1)]}


@pytest.mark.parametrize("answers, message", [
    ([None], "다른 아이 이름일 수 있는 말이 있어요. 그 말을 바꿔 적어 주세요."),
    ([True], "다른 아이 이야기가 들어 있어요. 그 부분을 빼고 다시 적어 주세요."),
    ([None, True], "다른 아이 이야기가 들어 있어요. 그 부분을 빼고 다시 적어 주세요."),
    ([False], None),
])
def test_revision_name_answer_keeps_its_action_and_error_contract(answers, message):
    model = Reply(answers)
    question = NameQuestion((), frozenset({"[TEST] 다른 아이"}), tuple("[TEST] 가린 문장" for _ in answers), None)
    if message is None:
        assert question.ask(model=model) is None
    else:
        with pytest.raises(ApiError) as caught:
            question.ask(model=model)
        assert (caught.value.status, caught.value.code, caught.value.message) == (422, "VALIDATION_FAILED", message)
    assert model.calls == 1


@pytest.mark.parametrize("error, calls", [(ModelError("[TEST] 통신 실패"), 1), (ModelError("[TEST] 형식 실패", format=True), 2)])
def test_revision_name_call_failure_only_asks_to_retry(error, calls, caplog):
    model = Reply(error=error)
    question = NameQuestion((), frozenset(), ("[TEST] 가린 문장",), None)
    with pytest.raises(ApiError) as caught:
        question.ask(model=model)
    assert (caught.value.status, caught.value.code, caught.value.message) == (
        422, "VALIDATION_FAILED", "다른 아이 이름인지 확인하지 못했어요. 잠시 뒤 다시 눌러 주세요.")
    assert model.calls == calls
    assert "error_type=ModelError" in caplog.text and "가린 문장" not in caplog.text
