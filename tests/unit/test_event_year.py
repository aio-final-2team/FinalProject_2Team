"""[TEST] 연도 없이 적은 날짜는 해가 바뀌는 때에도 맞는 해로 읽어요."""
from datetime import date

import pytest

from agents.compare.design_a.ports import event_check
from agents.dates import nearest
from app.modules.daily_notes.review import teacher_supplies_check

NOTICE, PLAN = date(2026, 12, 15), date(2026, 3, 1)


def check(line, today, since=None):
    return event_check([dict(id=1, document_id=1, source="notice", content=line, effective_from=since)], "현장학습", today)


@pytest.mark.parametrize(("line", "today", "since", "expected"), [
    ("1월 5일(화) 현장학습", date(2026, 12, 22), None, "2027-01-05"),
    ("1월 5일(화) 현장학습", date(2026, 12, 22), NOTICE, "2027-01-05"),
    ("12월 30일(수) 현장학습", date(2027, 1, 2), None, "2026-12-30"),
    ("12월 30일(수) 현장학습", date(2027, 1, 2), NOTICE, "2026-12-30"),
    ("12월 30일(수) 현장학습", date(2027, 1, 2), date(2027, 1, 2), "2026-12-30"),
    ("1월 1일(금) 현장학습", date(2026, 12, 31), NOTICE, "2027-01-01"),
    ("12월 31일(목) 현장학습", date(2027, 1, 1), NOTICE, "2026-12-31"),
    # 3월에 올린 1년 치 일정표는 반년이 지난 행사도, 다음 해 2월 행사도 그 학년도로 읽어요.
    ("6월 19일(금) 현장학습", date(2026, 12, 22), PLAN, "2026-06-19"),
    ("12월 24일(목) 현장학습", date(2026, 3, 2), PLAN, "2026-12-24"),
    ("2월 19일(금) 현장학습", date(2026, 3, 2), PLAN, "2027-02-19"),
    ("2026년 1월 5일(월) 현장학습", date(2026, 12, 22), NOTICE, "2026-01-05"),
])
def test_right_dates_have_no_conflict(line, today, since, expected):
    result = check(line, today, since)
    assert [f["date"] for f in result["facts"]] == [expected]
    assert result["conflicts"] == []


@pytest.mark.parametrize(("line", "today"), [
    ("1월 5일(월) 현장학습", date(2026, 12, 22)), ("1월 5일(수) 현장학습", date(2026, 12, 31)),
    ("1월 5일(월) 현장학습", date(2027, 1, 1)), ("12월 23일(목) 현장학습", date(2026, 12, 22)),
    ("12월 30일(목) 현장학습", date(2026, 12, 22)),
])
@pytest.mark.parametrize("since", [None, NOTICE])
def test_wrong_weekday_is_still_caught(line, today, since):
    assert [c["kind"] for c in check(line, today, since)["conflicts"]] == ["weekday"]


@pytest.mark.parametrize("since", [None, NOTICE])
@pytest.mark.parametrize("day", ["1월 32일", "13월 5일", "2월 29일"])
def test_impossible_date_is_still_caught(day, since):
    assert [c["kind"] for c in check(f"{day} 현장학습", date(2026, 12, 22), since)["conflicts"]] == ["invalid_date"]


@pytest.mark.parametrize("today", [date(2026, 12, 22), date(2026, 12, 31), date(2027, 1, 1)])
@pytest.mark.parametrize(("written", "held"), [("1월 5일(화)", False), ("1월 5일", False), ("1월 5일(월)", True), ("1월 6일", True)])
def test_teacher_supplies_for_a_january_event(today, written, held):
    row = dict(id=1, chunk_id=1, document_id=1, source="notice", content="- 1월 5일(화) 눈썰매 현장학습", effective_from=NOTICE)
    hold = teacher_supplies_check(today, f"{written} 눈썰매 현장학습 장갑", lambda query: [row])
    assert bool(hold) is held


def test_nearest_year():
    assert nearest(1, 5, date(2026, 12, 22)) == date(2027, 1, 5)
    assert nearest(12, 30, date(2027, 1, 2)) == date(2026, 12, 30)
    assert nearest(2, 29, date(2027, 12, 20)) == date(2028, 2, 29)
