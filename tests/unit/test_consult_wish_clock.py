"""[TEST] 보호자가 적은 상담 시각을 원 운영 시간 안의 시각으로 읽는다(12/24 QA: '화요일 4시'에 2시 후보만 나옴)."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.schedule import KST
from app.modules.consultations import slots

NOW = datetime(2026, 12, 24, 11, 0, tzinfo=KST)


@pytest.mark.parametrize("written,expected", [
    ("[TEST] 담주 화요일 4시 돼요?", {"weekdays": [1], "after": "16:00", "before": "16:30"}),
    ("[TEST] 화요일 4시반 어떠세요?", {"weekdays": [1], "after": "16:30", "before": "17:00"}),
    ("[TEST] 수요일 4시 반 이후요", {"weekdays": [2], "after": "16:30"}),
    ("[TEST] 3시~5시 사이", {"after": "15:00", "before": "17:00"}),
    ("[TEST] 오전 10시", {"after": "10:00", "before": "10:30"}),
    ("[TEST] 9시 반", {"after": "09:30", "before": "10:00"}),
])
def test_written_clock_without_am_pm_is_read_inside_open_hours(written, expected):
    """오전·오후 없이 적은 1~8시는 원이 여는 시간 안의 오후 시각이에요. '반'은 30분이에요."""
    assert slots.fallback_preference(written, NOW) == expected


def test_ai_reading_of_an_early_clock_is_moved_inside_open_hours(monkeypatch):
    """AI가 '4시'를 04:00으로 옮겨도 운영 시간 밖이라 16:00으로 읽어요. 운영 시간 안의 값은 그대로예요."""
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    replies = iter([{"weekdays": [1], "after": "04:00", "before": "04:30"}, {"after": "10:00", "before": None}])
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, timeout=None, retry_delays=None: SimpleNamespace(
        json=lambda system, user: next(replies)))
    assert slots.read_preference("[TEST] 화요일 4시", NOW) == {"weekdays": [1], "after": "16:00", "before": "16:30"}
    assert slots.read_preference("[TEST] 10시 이후", NOW) == {"after": "10:00"}


@pytest.mark.parametrize("written,expected", [
    ("[TEST] 오전 6시 이후", {"after": "06:00"}),
    ("[TEST] 오전 5시~10시", {"after": "05:00", "before": "10:00"}),
    ("[TEST] 오전 5시~오후 1시", {"after": "05:00", "before": "13:00"}),
    ("[TEST] 오전 6시부터 오후 1시까지", {"after": "06:00", "before": "13:00"}),
    ("[TEST] 오전 5시", {"after": "05:00", "before": "05:30"}),
    ("[TEST] 4시~5시", {"after": "16:00", "before": "17:00"}),
    ("[TEST] 4시~오후 5시", {"after": "16:00", "before": "17:00"}),
    ("[TEST] 4시 이후", {"after": "16:00"}),
    ("[TEST] 오후 4시 이후", {"after": "16:00"}),
])
def test_written_morning_is_not_moved_to_the_afternoon(written, expected):
    """오전이라고 적은 시각은 원이 열기 전이어도 그대로예요. 오전·오후를 안 적은 시각만 오후로 읽어요."""
    assert slots.fallback_preference(written, NOW) == expected


def test_ai_reading_of_a_morning_clock_is_kept():
    value = {"part_of_day": "am", "after": "06:00", "before": "10:00"}
    assert slots.checked_preference(dict(value)) == value
    assert slots.checked_preference({"part_of_day": None, "after": "04:00"}) == {"after": "16:00"}
