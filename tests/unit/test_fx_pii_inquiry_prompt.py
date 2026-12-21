"""[TEST] 보호자 선택 지침과 프롬프트 판이 실제 답변 작성 입력에 들어가요."""

import json

import pytest

from agents.graphs import answer


@pytest.mark.parametrize("entry", ["direct", "fixed"])
def test_version_and_preferences_reach_answer_graph(entry):
    calls = []

    class Model:
        def json(self, system, user):
            data = json.loads(user)
            calls.append((system, data))
            if "draft" in data:
                return dict(passed=True, issues=[])
            return dict(text="도시락을 준비해 주세요.", evidence=[dict(chunk_id=1, quote="도시락")])

    model = Model()
    preferences = [{"content": "도시락을 준비하고 싶어요"}]
    chunks = [dict(chunk_id=1, score=1, content="보호자 선택에 따라 급식 또는 도시락을 준비해요.")]
    if entry == "direct":
        result = answer.write_answer("점심은 어떻게 준비하나요?", chunks, model, model, preferences=preferences)
    else:
        result = answer.draft_answer("점심은 어떻게 준비하나요?",
                                     lambda kind, _: chunks if kind == "notice" else [],
                                     model, model, preferences=preferences)
    assert result["check_result"]["passed"]
    system, data = calls[0]
    assert "version: t14-v0.6" in system
    assert "그 선택을 적용한 답을 쓴다" in system
    assert "이번 질문이 다르게 요청하면 질문을 따른다" in system
    assert "바람 자체를 원이 정한 사실처럼 쓰지 않는다" in system
    assert data["preferences"] == preferences
