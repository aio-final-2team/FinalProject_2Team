"""[TEST] 확인된 시각과 원문 그대로 둘 시각을 구분해요."""

import pytest

from app.core.care import sort_minute


@pytest.mark.parametrize("value,expected", [
    ("오전 10시 반", 630), ("오후 2시 30분", 870), ("12시 30분", 750), ("오후 12시", 720),
    ("00:00", 0), ("23:59", 1439), ("오전 간식 후", None), ("하원 말고 점심", None), ("오후 간식 후", None),
    ("12:30 말고 13:30", None), ("2시", None), ("오전 13시", None), ("12:60", None), ("4시 10분 전", None),
])
def test_exact_clock_only(value, expected):
    assert sort_minute(value) == expected
