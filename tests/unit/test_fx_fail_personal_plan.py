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
    ("12월 24일", 14, True), ("12월 23일", 15, False), ("2026-01-08", -1, False),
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
    assert not plan("어제", call, received=TODAY - timedelta(days=14))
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

    calls = [read(f"1월 {7 - n}일", n) for n in range(MAX_CALLS + 1)]
    body = " ".join(call["quote"] for call in calls)
    earlier = [read("앞 질문", 0)] * MAX_CALLS
    assert plan(body, *earlier, calls[0], *calls) == [
        ("child_records", c["args"]) for c in calls[:MAX_CALLS]]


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
