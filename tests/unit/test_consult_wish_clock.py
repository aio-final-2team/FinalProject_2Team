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


def test_rechoice_keeps_missing_initial_conditions_and_overrides_updated_ones():
    initial = {"date_from": "2026-12-29", "date_to": "2026-12-29", "after": "14:00",
               "before": "16:00", "except_dates": ["2026-12-30"]}
    assert slots.continue_preference(initial, None) == initial
    assert slots.continue_preference(initial, {"date_from": "2027-01-08", "date_to": "2027-01-08",
                                               "part_of_day": "am"}) == {
        "date_from": "2027-01-08", "date_to": "2027-01-08", "part_of_day": "am",
        "except_dates": ["2026-12-30"]}
    changed = {**initial, "except_dates": ["2027-01-08"]}
    assert slots.continue_preference(changed, {"date_from": "2027-01-08", "date_to": "2027-01-08"}) == {
        "date_from": "2027-01-08", "date_to": "2027-01-08", "after": "14:00", "before": "16:00"}


@pytest.mark.parametrize("written,reply,expected", [
    # 보호자가 오전이라고 적었으면 AI가 part_of_day를 비워도 그대로 둬요
    ("[TEST] 오전 5시 이후", {"after": "05:00"}, {"after": "05:00"}),
    ("[TEST] 오전 5시", {"after": "05:00", "before": "05:30"}, {"after": "05:00", "before": "05:30"}),
    ("[TEST] 오전 5시~6시", {"after": "05:00", "before": "06:00"}, {"after": "05:00", "before": "06:00"}),
    ("[TEST] 05:00~14:00", {"after": "05:00", "before": "14:00"}, {"after": "05:00", "before": "14:00"}),
    ("[TEST] 05:00~10:00", {"after": "05:00", "before": "10:00"}, {"after": "05:00", "before": "10:00"}),
    ("[TEST] 11시~2시", {"after": "11:00", "before": "02:00"}, {"after": "11:00", "before": "14:00"}),
    ("[TEST] 4시~6시", {"after": "04:00", "before": "06:00"}, {"after": "16:00", "before": "18:00"}),
    ("[TEST] 5시~7시", {"after": "05:00", "before": "07:00"}, {"after": "17:00", "before": "19:00"}),
    ("[TEST] 4:30 이후", {"after": "04:30"}, {"after": "16:30"}),
    # 앞자리 0을 붙인 시각은 24시간제로 적은 시각이라 옮기지 않아요
    ("[TEST] 06:00 이후", {"after": "06:00"}, {"after": "06:00"}),
    ("[TEST] 05:00~06:00", {"after": "05:00", "before": "06:00"}, {"after": "05:00", "before": "06:00"}),
    ("[TEST] 05:30~2시", {"after": "05:30", "before": "02:00"}, {"after": "05:30", "before": "14:00"}),
])
def test_ai_and_fallback_keep_written_morning_and_range_end(monkeypatch, written, reply, expected):
    """두 경로 모두 적은 오전은 지키고, 시작만 옮겨 범위가 뒤집히면 옮기지 않아 끝 시각을 잃지 않아요."""
    assert slots.fallback_preference(written, NOW) == expected
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "fake-model")
    monkeypatch.setattr(slots, "fallback_preference", lambda *_: pytest.fail("[TEST] AI 값을 그대로 써야 해요"))
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, timeout=None, retry_delays=None: SimpleNamespace(
        json=lambda system, user: dict(reply, part_of_day=None)))
    assert slots.read_preference(written, NOW) == expected


@pytest.mark.parametrize("value", [{"after": "05:00", "before": "05:00"}, {"after": "15:00", "before": "14:00"}])
def test_ai_range_that_cannot_be_read_is_rejected(value):
    with pytest.raises(ValueError):
        slots.checked_preference(value)
