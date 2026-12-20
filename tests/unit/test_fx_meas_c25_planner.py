"""[TEST] 만남 요청은 모델이 항목으로 나누고 기존 분류 경계는 지켜요."""
import json
from types import SimpleNamespace

import pytest

from app.modules.requests import supervisor

INTRO = "지유가 달력을 볼 때마다 하루 일과를 물어봐요. "
VISIT = "크리스마스 행사 날인 12월 23일 오후에 따로 찾아뵙고 집에서 지내는 이야기를 나누고 싶어요."
BODY = INTRO + VISIT


def test_planner_explains_implicit_consultation_and_keeps_exact_spans():
    calls = []

    def answer(system, user):
        calls.append((system, json.loads(user)))
        assert "상담이라는 낱말이 없어도" in system
        assert "직접 만나 이야기" in system
        return dict(items=[dict(work_type="inquiry", quote=INTRO),
                           dict(work_type="consultation", quote=VISIT)])

    _, parts = supervisor.classify_items("inquiry", BODY, SimpleNamespace(json=answer))
    assert [(kind, span) for kind, span, _ in parts] == [
        ("inquiry", (0, len(INTRO))), ("consultation", (len(INTRO), len(BODY)))]
    assert len(calls) == 1
    assert calls[0][1]["body"] == BODY
    assert calls[0][1]["request_type"] == "inquiry"


@pytest.mark.parametrize("items", [
    [dict(work_type="consultation", quote=BODY)],  # 선택한 문의가 빠지면 계획을 버려요.
    [dict(work_type="inquiry", quote=INTRO), dict(work_type="consultation", quote=VISIT[:-1])],
])
def test_invalid_plan_still_falls_back_without_guessing(items):
    _, parts = supervisor.classify_items("inquiry", BODY, SimpleNamespace(json=lambda *_: dict(items=items)))
    assert [(kind, span) for kind, span, _ in parts] == [("inquiry", (0, len(BODY)))]


def test_legacy_never_receives_a_planner_instruction():
    calls = []
    proposal = dict(topic_key="other", intent="notice")
    result = supervisor.classify_request("inquiry", BODY,
                                        SimpleNamespace(json=lambda *args: calls.append(args) or proposal))
    assert result is proposal
    assert len(calls) == 1
    assert "추가로 items" not in calls[0][0]
    assert "상담이라는 낱말이 없어도" not in calls[0][0]
