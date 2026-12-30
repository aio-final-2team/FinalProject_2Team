"""글 속 날짜를 달력의 날로 바꾸는 시험."""

from datetime import date

import pytest

from app.core.written_dates import date_span


@pytest.mark.parametrize("line,expected", [
    ("출발: 09:30 원에서 출발", None),
    ("1월 4일(월)", "2027-01-04"),  # 11월 시행 자료의 1월은 다음 해
    ("2026년 11월 16일(월) ~ 21일(토)", "2026-11-16~2026-11-21"),
    ("12-18(금)", "2026-12-18")])
def test_written_dates_become_calendar_days(line, expected):
    assert date_span(line, date(2026, 11, 16)) == expected
