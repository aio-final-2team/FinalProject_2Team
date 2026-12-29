"""행사 이름을 맞추는 옛 행사 점검 규칙과, 글 속 날짜를 달력의 날로 바꾸는 시험."""

from datetime import date

import pytest

from app.core.written_dates import date_span
from app.modules.documents.conflicts import normalize_label


def test_different_event_with_similar_name_is_not_compared():
    assert normalize_label("2학기 개학") != normalize_label("개학")
    assert normalize_label("재롱잔치 총연습") != normalize_label("**재롱잔치** (햇살 구민회관 소강당, 10:30)")
    assert normalize_label("12월 재롱잔치 초대장") == "재롱잔치"
    assert normalize_label("만 3세반 숲 체험 안내") == "숲 체험"


@pytest.mark.parametrize("line,expected", [
    ("출발: 09:30 원에서 출발", None),
    ("1월 4일(월)", "2027-01-04"),  # 11월 시행 자료의 1월은 다음 해
    ("2026년 11월 16일(월) ~ 21일(토)", "2026-11-16~2026-11-21"),
    ("12-18(금)", "2026-12-18")])
def test_written_dates_become_calendar_days(line, expected):
    assert date_span(line, date(2026, 11, 16)) == expected
