"""[TEST] 자기 아이 자료만 현재 질문의 날짜와 항목에 묶는다."""

from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.graphs.role_tools import Toolbox
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem

TODAY = date(2026, 1, 7)
RID, PARENT = uuid4(), uuid4()
SCOPE = Scope(uuid4(), uuid4(), PARENT, TODAY, child_id=uuid4(), guardian_id=PARENT)
EVENT = Incident(SCOPE.org_id, RID, "request", RID, 1, "inquiry", SCOPE, "[TEST]")


def plan(body, *calls, received=TODAY, event=EVENT):
    inputs = dict(asked_on=received, care_sources=list(calls))
    return Toolbox(Mock(), event, WorkItem(1, "inquiry"), inputs).reply_reads(body)


def read(quote, days, name="child_records", **extra):
    return dict(quote=quote, tool=name, args=dict(date=str(TODAY - timedelta(days=days)), **extra))


@pytest.mark.parametrize("quote,days,ok", [
    ("작년 이맘때", 366, True), ("재작년", 367, False), ("2026-01-08", -1, False),
    ("지난 월요일", 2, True), ("그제", 2, True), ("이틀 전에", 2, True), ("당시 모습", 1, True),
    ("그럼 급식은요?", 5, True), ("잠은요?", 3, True), ("그런데 사진은유?", 7, True),
])
def test_dates_only_need_the_current_quote_and_valid_window(quote, days, ok):
    call = read(quote, days)
    assert plan(quote, call) == ([("child_records", call["args"])] if ok else [])


def test_relative_date_is_resolved_once_from_receipt():
    call = read("어제", 2, "daily_notes")
    assert plan("어제", call, call, received=TODAY - timedelta(days=1)) == [
        ("daily_notes", dict(date="2026-01-05"))]
    assert not plan("어제", call, received=TODAY - timedelta(days=3))
    assert not plan("그럼 급식은요?", read("지난 금요일", 5))


def test_rejects_foreign_instructions_ids_and_scopes():
    call = read("오늘", 0)
    assert not plan("오늘", read("오늘", 0, org_id=str(uuid4())), read("이전 항목", 0), dict(call, args={"date": []}))
    assert not plan("오늘", call, event=replace(EVENT, scope=replace(SCOPE, actor_id=uuid4())))
    assert not plan("오늘", call, event=replace(EVENT, scope=replace(SCOPE, child_id=None)))


@pytest.mark.parametrize("child", [str(SCOPE.child_id), str(uuid4()), None, ["x"]],
                         ids=["same", "other", "null", "list"])
@pytest.mark.parametrize("name,args", [
    ("child_records", {"date": str(TODAY)}), ("daily_notes", {"date": str(TODAY)}), ("care", {"date": str(TODAY)}),
    ("forecast", {"date": str(TODAY)}), ("documents", {"doc_type": "notice", "query": "준비물"}),
    ("law_article", {"key": "infection"}),
])
def test_child_id_from_ai_is_dropped_not_the_read(name, args, child):
    """아이는 서버가 정한다. AI가 어떤 값을 붙여도 조회는 그대로 하고 그 값은 도구로 넘기지 않는다."""
    beside = read("오늘", 0, "daily_notes" if name == "child_records" else "child_records")
    call = dict(quote="오늘", tool=name, args=dict(args, child_id=child))
    assert plan("오늘", call, beside) == [(name, args), (beside["tool"], beside["args"])]


def test_call_limit_is_per_item_after_matching_and_deduplication():
    from agents.graphs.gather import MAX_CALLS

    calls = [dict(tool="documents", quote=f"준비물 {n}", args=dict(doc_type="notice", query=f"준비물 {n}"))
             for n in range(MAX_CALLS + 1)]
    body = " ".join(call["quote"] for call in calls)
    assert plan(body, *[read("앞 질문", 0)] * MAX_CALLS, calls[0], *calls, read("준비물 0", 0)) == [
        *(("documents", c["args"]) for c in calls[:MAX_CALLS]), ("child_records", {"date": str(TODAY)})]


def span(days, until, name="child_records"):
    return dict(quote="낮잠은요?", tool=name, args=dict(date=str(TODAY - timedelta(days=days)), until=until))


def days_ago(calls):
    return [(TODAY - date.fromisoformat(args["date"])).days for _, args in calls]


def test_a_whole_week_is_read_day_by_day_and_an_excluded_day_stays_out():
    week = span(9, str(TODAY - timedelta(days=3)))
    assert days_ago(plan("낮잠은요?", week)) == [9, 8, 7, 6, 5, 4, 3]
    apart = span(9, str(TODAY - timedelta(days=7))), span(5, str(TODAY + timedelta(days=2)))
    assert days_ago(plan("낮잠은요?", *apart)) == [9, 8, 7, 5, 4, 3, 2, 1, 0]
    assert days_ago(plan("낮잠은요?", span(1, None))) == [1]
    for wrong in (str(TODAY - timedelta(days=10)), ["어제"], "내일"):
        assert not plan("낮잠은요?", span(9, wrong))


@pytest.mark.parametrize("days,opened,unread", [
    (40, 31, "2025년 11월 28일~2025년 12월 7일 아이 기록"),
    (400, 31, "2024년 12월 3일~2025년 12월 7일 아이 기록"),
    (30, 31, None),
])
def test_days_beyond_the_cost_limit_are_named_not_dropped_in_silence(days, opened, unread):
    calls = [span(days, str(TODAY), name) for name in ("child_records", "daily_notes")]
    box = Toolbox(Mock(), EVENT, WorkItem(1, "inquiry"), dict(asked_on=TODAY, care_sources=calls))
    found = box.reply_reads("낮잠은요?")
    assert len(found) == opened * 2 and max(days_ago(found)) == 30
    assert box.missed == ([unread] if unread else [])


def test_one_day_before_the_window_is_told():
    box = Toolbox(Mock(), EVENT, WorkItem(1, "inquiry"), dict(asked_on=TODAY, care_sources=[span(400, None)]))
    assert not box.reply_reads("낮잠은요?") and box.missed == ["2024년 12월 3일 아이 기록"]


def test_document_only_plan_keeps_the_query_and_fallback_preserves_the_first_request():
    from agents.graphs.answer import related_questions
    from app.modules.documents.reply_service import _queries
    from app.modules.documents.tools import MAX_QUERY

    body = "[TEST] 돌봄교실 신청 기한이 언제예요? " + "항상 감사합니다. " * 20
    args = dict(doc_type="notice", query="돌봄교실 신청 기한")
    assert plan(body, dict(tool="documents", quote="돌봄교실 신청 기한", args=args)) == [("documents", args)]
    token = related_questions.set(("겨울방학에 대한 안내를 받았어요.",))
    try:
        queries = _queries(body)
        assert "돌봄교실" in queries[0] and "겨울방학" in queries[1]
        assert all(0 < len(q) <= MAX_QUERY for q in queries)
    finally:
        related_questions.reset(token)
