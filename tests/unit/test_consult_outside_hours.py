"""[TEST] 바란 때가 원이 상담하는 시간 밖인지는 AI가 읽은 값과 원 시간을 코드가 견줘서 정해요."""
from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pytest

from agents.graphs.role_tools import outside_reply
from app.core.schedule import KST
from app.modules.consultations import slots

TODAY = date(2026, 12, 30)  # 수요일
CLOSED = [(date(2027, 1, 1), None)]


@pytest.mark.parametrize("wish,outside", [
    ({"after": "19:00", "before": "19:30"}, True),
    ({"after": "18:00", "before": "18:30"}, True),  # '6시쯤'
    ({"before": "09:00"}, True),
    ({"weekdays": [5, 6]}, True),
    ({"date_from": "2027-01-01", "date_to": "2027-01-01", "part_of_day": "am"}, True),  # 쉬는 날
    ({"after": "17:30"}, False),
    ({"before": "09:30"}, False),
    ({"part_of_day": "pm"}, False),
    ({"weekdays": [4, 5]}, False),
    ({"date_from": "2027-02-08", "date_to": "2027-02-08", "after": "19:00"}, False),  # 두 주 뒤는 다른 까닭으로 물어요
])
def test_only_a_wish_that_never_meets_open_hours_is_outside(wish, outside):
    settled = slots.settle_wish(dict(wish), TODAY, CLOSED)
    assert settled == dict(wish, **({"outside_hours": True} if outside else {}))
    assert slots.settle_wish(settled, TODAY, CLOSED) == settled


def test_a_wish_that_fits_wins_over_one_that_does_not():
    evening, thursday = {"weekdays": [1], "after": "18:00"}, {"weekdays": [3], "after": "14:00"}
    read = slots.checked_preference({**evening, "others": [thursday, dict(thursday), {}]})
    assert read == {**evening, "others": [thursday]}
    assert slots.settle_wish(read, TODAY, CLOSED) == thursday
    saturday = {"weekdays": [5], "after": "10:00", "before": "10:30"}
    both = slots.settle_wish({"weekdays": [0, 1, 2, 3, 4], "after": "18:30", "others": [saturday]}, TODAY, CLOSED)
    assert both["outside_hours"] and both["others"] == [saturday]
    assert slots.wish_label(both) == "평일 18:30부터 또는 토요일 10:00~10:30"
    for empty in (None, {}, {"invalid_date": True}):
        assert slots.settle_wish(empty, TODAY, CLOSED) == empty


@pytest.mark.parametrize("others", ["저녁", ["저녁"], [{"after": "7시"}]])
def test_a_broken_second_wish_is_not_trusted(others):
    with pytest.raises(ValueError):
        slots.checked_preference({"after": "15:00", "others": others})


NEW_YEAR = {"date_from": "2027-01-01", "date_to": "2027-01-01", "after": "16:00", "before": "16:30"}


@pytest.mark.parametrize("second,expected", [
    ({"weekdays": [4], "after": "16:00", "before": "16:30"},) * 2,  # 요일만 말한 글이면 다음 주 금요일이 남아요
    (NEW_YEAR, NEW_YEAR),  # '1월 1일'을 짚은 글이면 그대로예요
    (TimeoutError("[TEST]"), NEW_YEAR),
])
@pytest.mark.parametrize("first", [NEW_YEAR, dict(NEW_YEAR, date_to="2027-01-02", weekdays=[4, 5])])
def test_a_closed_weekday_is_asked_about_once_more(first, second, expected):
    model = Mock()
    model.json.side_effect = [first, second]
    read = slots.read_preference("[TEST] 금요일 오후 4시", datetime(2026, 12, 30, 10, tzinfo=KST), model=model, closed=CLOSED)
    assert read == (first if isinstance(second, Exception) else expected)
    assert model.json.call_count == 2 and "1월 1일은 원이 쉬는 날" in model.json.call_args.args[0]


def test_a_day_the_kindergarten_closes_itself_is_asked_about_too():
    tuesday, closed = {"date_from": "2027-01-05", "date_to": "2027-01-05"}, [*CLOSED, (date(2027, 1, 4), date(2027, 1, 5))]
    model = Mock()
    model.json.return_value = tuesday
    now = datetime(2026, 12, 30, 10, tzinfo=KST)
    assert slots.read_preference("[TEST] 화요일이요", now, model=model, closed=closed) == tuesday
    assert model.json.call_count == 2 and "1월 5일은 원이 쉬는 날" in model.json.call_args.args[0]
    assert slots.settle_wish(tuesday, TODAY, closed)["outside_hours"]


@pytest.mark.parametrize("wish", [
    {"date_from": "2027-01-02", "date_to": "2027-01-02"},  # 토요일은 어느 주든 쉬어요
    {"weekdays": [4]}, {"date_from": "2026-12-31", "date_to": "2027-01-01"},
    {"date_from": "2027-01-05", "date_to": "2027-01-05"},
    {"date_from": "2027-02-08", "date_to": "2027-02-08"},
])
def test_other_days_are_read_once(wish):
    model = Mock()
    model.json.return_value = wish
    assert slots.read_preference("[TEST] 그날이요", datetime(2026, 12, 30, 10, tzinfo=KST), model=model, closed=CLOSED) == wish
    assert model.json.call_count == 1


def candidate(day, hour):
    start = datetime.fromisoformat(f"{day}T{hour}").replace(tzinfo=KST)
    return {"start": start, "end": start + timedelta(minutes=30)}


def test_two_wishes_are_both_ranked_and_a_closed_day_keeps_its_clock():
    now = datetime(2026, 12, 30, 9, tzinfo=KST)
    monday, tuesday, wednesday = candidate("2027-01-04", "15:00"), candidate("2027-01-05", "10:00"), candidate("2027-01-06", "10:00")
    both = {"weekdays": [0], "after": "15:00", "others": [{"weekdays": [2], "part_of_day": "am"}]}
    assert sorted([tuesday, wednesday, monday], key=slots.preference_key(both, now)) == [monday, wednesday, tuesday]
    # 토요일 10시를 바라면 금요일 저녁이 아니라 등원일 10시가 가까워요.
    near = slots.near_wish({"weekdays": [5], "after": "10:00", "before": "10:30", "outside_hours": True}, TODAY, CLOSED)
    assert min([candidate("2026-12-31", "17:30"), monday, tuesday], key=slots.preference_key(near, now)) == tuesday


@pytest.mark.parametrize("mode,shown", [("video", "19:00부터 · 화상"), ("in_person", "19:00부터 · 대면"), (None, "19:00부터")])
def test_teacher_card_says_when_how_and_what_the_app_cannot_do(mode, shown):
    draft = outside_reply({"after": "19:00", "outside_hours": True}, mode)
    first, second = [issue["problem"] for issue in draft.payload["check_result"]["issues"]]
    assert first == f"보호자가 상담 시간(평일 09:00~18:00) 밖의 때를 바라세요. 바란 때: {shown}"
    assert second == "앱 예약과 화상 방은 원 상담 시간 안에서만 만들 수 있어요."
    assert not draft.payload["text"]
