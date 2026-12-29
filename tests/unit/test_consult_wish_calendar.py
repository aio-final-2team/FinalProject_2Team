"""[TEST] 연말 달력과 모순된 날짜를 고르지 않는 상담 희망 읽기예요."""
import json
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from app.core.constants import CONSULTATION_WINDOW_DAYS
from app.core.schedule import KST
from app.modules.consultations import ports, slots
from app.modules.requests.requests import _slot_candidates

NOW = datetime(2026, 12, 28, 9, tzinfo=KST)
WRONG = dict(date_from="2027-01-01", date_to="2027-01-01", weekdays=[3])
RIGHT = dict(date_from="2026-12-31", date_to="2026-12-31", weekdays=[3])


def test_calendar_uses_korean_today_and_includes_the_last_allowed_day():
    data = slots.preference_input("[TEST] 목요일 010-1234-5678", NOW.astimezone(timezone.utc))
    assert data["today"] == data["calendar"][0] == "2026-12-28 (월)"
    assert data["calendar"][3] == "2026-12-31 (목)"
    assert data["calendar"][-1] == "2027-01-11 (월)"
    assert len(data["calendar"]) == CONSULTATION_WINDOW_DAYS + 1
    assert "010-1234-5678" not in data["text"]
    # 오전·오후 없이 적은 '4시 이전'을 읽을 수 있게 원이 여는 시간도 함께 줘요.
    assert data["school_work_hours"] == {"opens": "09:00", "closes": "18:00"}
    midnight = NOW.replace(hour=0, minute=1).astimezone(timezone.utc)
    assert slots.preference_input("[TEST] 내일", midnight)["today"] == "2026-12-28 (월)"


@pytest.mark.parametrize("weekdays", [[3], [0, 3]])
def test_a_single_day_with_a_different_weekday_is_a_format_error(weekdays):
    with pytest.raises(ValueError):
        slots.checked_preference(dict(WRONG, weekdays=weekdays))
    assert slots.checked_preference(RIGHT) == dict(date_from="2026-12-31", date_to="2026-12-31")
    span = dict(WRONG, date_from="2026-12-28")
    assert slots.checked_preference(span)["weekdays"] == [3]


@pytest.mark.parametrize("second,expected", [(RIGHT, dict(date_from="2026-12-31", date_to="2026-12-31")),
    (WRONG, {"invalid_date": True}), (TimeoutError("[TEST]"), {"invalid_date": True})])
def test_retry_uses_the_same_calendar_and_never_guesses_after_a_conflict(second, expected):
    model = Mock()
    model.json.side_effect = [WRONG, second]
    assert slots.read_preference("[TEST] 목요일 5시", NOW, model=model, fallback=WRONG) == expected
    assert model.json.call_count == 2
    before, after = model.json.call_args_list
    assert json.loads(before.args[1]) == json.loads(after.args[1]) == slots.preference_input("[TEST] 목요일 5시", NOW)
    assert "날짜와 요일이 다르다" in after.args[0]


def test_rejected_date_produces_no_candidates_in_both_query_paths():
    rejected = {"invalid_date": True}
    # 두 경로 모두 잘못 읽은 날을 조회하거나 저장하지 않고 기존 '다른 날짜' 흐름으로 넘겨요.
    assert _slot_candidates(None, {}, object(), NOW, rejected) == []
    assert ports.available(None, None, {}, object(), NOW.date(), rejected) == []
    assert slots.propose_slots(None, {}, {}, object(), explicit=rejected) == []


def test_model_absent_and_non_calendar_failures_keep_the_existing_fallback(monkeypatch):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    model = Mock()
    model.json.side_effect = TimeoutError("[TEST]")
    assert slots.read_preference("[TEST] 목요일 5시", NOW, model=model) == slots.fallback_preference("[TEST] 목요일 5시", NOW)
    assert model.json.call_count == 1


@pytest.mark.parametrize("first,second,expected", [
    (RIGHT, dict(RIGHT, after="11:00", before="11:30"), dict(date_from="2026-12-31", date_to="2026-12-31", after="11:00", before="11:30")),
    (RIGHT, dict(RIGHT, before="16:00"), dict(date_from="2026-12-31", date_to="2026-12-31", before="16:00")),
    ({}, {}, None),  # 지난 일·안 되는 시각인지도 AI가 정해요.
    (RIGHT, TimeoutError("[TEST]"), dict(date_from="2026-12-31", date_to="2026-12-31")),
    (RIGHT, [], dict(date_from="2026-12-31", date_to="2026-12-31")),
    ({}, TimeoutError("[TEST]"), None),
    (RIGHT, WRONG, dict(date_from="2026-12-31", date_to="2026-12-31")),
    (WRONG, RIGHT, dict(date_from="2026-12-31", date_to="2026-12-31")),
    (WRONG, [], {"invalid_date": True}),
])
def test_written_time_retry_shares_the_date_retry_and_keeps_a_valid_first_answer(first, second, expected):
    model = Mock()
    model.json.side_effect = [first, second]
    body = "[TEST] 지난번 11시에 다녀왔어요. 목요일 상담 부탁해요"
    assert slots.read_preference(body, NOW, model=model, fallback=WRONG) == expected
    assert model.json.call_count == 2
    before, after = model.json.call_args_list
    assert json.loads(before.args[1]) == json.loads(after.args[1]) == slots.preference_input(body, NOW)
    assert ("글에 적힌 시각이 답에 없다" in after.args[0]) == (first != WRONG)
    if first != WRONG:
        assert "지난 일이나 안 된다는 시각이면 그대로 비워" in after.args[0]


@pytest.mark.parametrize("body,answer", [("[TEST] 목요일 상담 부탁해요", RIGHT),
    ("[TEST] 11시 이후 부탁해요", {"after": "11:00"}), ("[TEST] 4시 이전 부탁해요", {"before": "16:00"})])
def test_without_a_missing_written_time_the_model_is_called_once(body, answer):
    model = Mock()
    model.json.return_value = answer
    assert slots.read_preference(body, NOW, model=model) == slots.checked_preference(answer)
    assert model.json.call_count == 1
