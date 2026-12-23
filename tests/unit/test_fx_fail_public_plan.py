"""[TEST] A의 예보 날짜와 법령 키는 실제 조회 전에 검증한다."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest

from agents.graphs.role_tools import Toolbox
from app.modules.documents.public_sources import FORECAST_DAYS, law_topics
from app.modules.orchestration.interfaces import WorkItem
from tests.unit.test_fx_fail_personal_plan import EVENT, TODAY


def box(kind="inquiry", **inputs):
    return Toolbox(Mock(), replace(EVENT, request_type=kind), WorkItem(1, kind), inputs)


@pytest.mark.parametrize("offset", [-1, 0, 1, FORECAST_DAYS, FORECAST_DAYS + 1])
def test_explicit_dates_and_forecast_window(offset):
    stamp = str(TODAY + timedelta(days=offset))
    question = f"[TEST] {stamp}에 비가 올까요?"
    call = dict(quote=question, tool="forecast", args=dict(date=stamp))
    calls = box(care_sources=[call, call]).reply_reads(question)
    assert calls == ([("forecast", call["args"])] if 0 <= offset <= FORECAST_DAYS else [])


@pytest.mark.parametrize("quote,offset,expected", [
    ("내일 예보", 1, 0), ("오늘 예보", 0, None), ("내일 예보", 0, 0), ("내일 예보", 2, None),
    ("모레 예보", 2, 1), ("어제 예보", 0, None), ("1월 8일 예보", 2, None),
])
def test_delayed_forecast_keeps_the_day_asked(quote, offset, expected):
    call = dict(quote=quote, tool="forecast", args=dict(date=str(TODAY + timedelta(days=offset))))
    calls = box(care_sources=[call], asked_on=TODAY - timedelta(days=1)).reply_reads(quote)
    assert calls == ([] if expected is None else [("forecast", {"date": str(TODAY + timedelta(days=expected))})])


@pytest.mark.parametrize("name,args", [
    ("forecast", {}), ("forecast", {"date": ""}), ("forecast", {"date": "invalid"}),
    ("forecast", {"date": str(TODAY), "org_id": "fake"}), ("law_article", {"key": "invalid"}),
    ("law_article", {"key": []}), ("law_article", {}), ("law_article", {"key": "infection", "url": "fake"}),
])
def test_malformed_public_calls_are_never_sent(name, args):
    call = dict(quote="질문", tool=name, args=args)
    tools = box(care_sources=[call])
    assert not tools.reply_reads("질문")
    with pytest.raises(ValueError):
        tools.call(name, args)
    assert not tools.ports.reply.mock_calls


@pytest.mark.parametrize("kind", ["inquiry", "complaint"])
def test_only_registered_law_keys_and_this_question(kind):
    key = next(iter(law_topics()))
    args = {"key": key}
    call = dict(quote="조문", tool="law_article", args=args)
    plan = box(kind, care_sources=[dict(call, quote="이전 질문"), call, call])
    assert plan.reply_reads("조문") == [("law_article", args)]
    assert not plan.reply_reads("다른 질문")


@pytest.mark.parametrize("kind", ["inquiry", "complaint", "consultation"])
def test_planner_offers_only_permitted_tools(kind):
    from agents.graphs.role_tools import SourceClassifier

    model = Mock()
    model.json.return_value = {}
    SourceClassifier(model, kind, TODAY).json("[TEST]", "{}")
    prompt, _ = model.json.call_args.args
    assert "law_article" in prompt and all(key in prompt for key in law_topics())
    for tool in ("forecast", "daily_notes", "child_records"):
        assert (tool in prompt) == (kind != "complaint")


def test_mixed_dates_and_short_month_day_use_the_quoted_day():
    calls = [
        dict(tool="daily_notes", quote="어제와 오늘", args={"date": str(TODAY - timedelta(days=1))}),
        dict(tool="forecast", quote="1/8 예보", args={"date": str(TODAY + timedelta(days=1))}),
    ]
    assert box(care_sources=calls).reply_reads("어제와 오늘 보내신 것, 1/8 예보") == [
        (c["tool"], c["args"]) for c in calls]
