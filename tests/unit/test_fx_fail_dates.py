"""[TEST] 조회일과 실제 KST 후보를 원문 희망일에 맞춘다."""

from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.graphs.dispatch import dispatch
from agents.graphs.role_tools import Toolbox
from app.core.schedule import KST
from app.modules.orchestration.interfaces import Claim, WorkItem
from app.modules.requests.supervisor import Dialogue
from tests.unit.test_a_dispatch import EVENT, p as p, run

TODAY = EVENT.scope.today


def candidate(day):
    start = datetime.combine(day, time(8, 30), KST).astimezone(timezone.utc)
    return dict(start=start, end=start + timedelta(minutes=30))


@pytest.mark.parametrize("offset", [-1, 0, 1, 14, 15])
def test_only_user_date_within_window(p, offset):
    day = TODAY + timedelta(days=offset)
    p.schedule.consult_slots.return_value = [candidate(day)]
    result, = run(p, "consultation", f"[TEST] {day}에 담임 상담을 신청합니다.")
    if 0 <= offset <= 14:
        assert p.schedule.consult_slots.call_args.args[-2] == day
        assert result.cards[0].payload["slots"] == [candidate(day)]
    else:
        p.schedule.consult_slots.assert_not_called()
        assert result.needs_info and not result.holds and not result.reports


@pytest.mark.parametrize("relative", ["내일", "모레"])
def test_current_message_overrides_old_preference(p, relative):
    first = f"[TEST] {TODAY}에 신청합니다."
    last = f"대신 {relative} 신청합니다."
    msg = Dialogue([dict(body=first), dict(body=last)])
    run(p, "consultation", msg)
    assert p.schedule.consult_slots.call_args.args[-2] == TODAY + timedelta(days=1 if relative == "내일" else 2)


def test_a_time_in_the_next_message_keeps_the_earlier_day(p):
    day = TODAY + timedelta(days=3)
    run(p, "consultation", Dialogue([dict(body=f"[TEST] {day}에 뵙고 싶어요."), dict(body="오후 언제가 좋으세요?")]))
    assert p.schedule.consult_slots.call_args.args[-2] == day


@pytest.mark.parametrize("fmt", ["%m월 %d일", "%Y년 %m월 %d일", "%m/%d"])
def test_date_quote_ignores_unrelated_background(p, fmt):
    day = TODAY + timedelta(days=4)
    quote = day.strftime(fmt)
    body = f"[TEST] {TODAY}에 말씀드린 대로 {quote} 상담 신청합니다."
    model = Mock()
    model.json.return_value = dict(items=[dict(quote=body, work_type="consultation", slot_quote=quote)])
    run(p, "consultation", body, supervisor=model)
    assert p.schedule.consult_slots.call_args.args[-2] == day


def test_an_unquoted_date_cannot_override_the_parent(p):
    day = TODAY + timedelta(days=3)
    body = f"[TEST] {day} 방문하고 싶습니다."
    model = Mock()
    model.json.return_value = dict(items=[dict(quote=body, work_type="consultation", slot_quote="내일")])
    worker = Mock()
    worker.json.side_effect = [dict(tool="consult_slots", args={"date": str(TODAY + timedelta(days=1))}),
                               dict(tool="write_card", args=dict(kind="consult_slots", payload={}))]
    run(p, "consultation", body, supervisor=model, workers=dict(schedule=worker))
    assert [c.args[-2] for c in p.schedule.consult_slots.call_args_list] == [day]


@pytest.mark.parametrize("same", [True, False])
def test_today_is_not_an_invitation_to_include_later_slots(p, same):
    wrong = candidate(TODAY + timedelta(days=1))
    p.schedule.consult_slots.return_value = [wrong] + ([candidate(TODAY)] if same else [])
    result, = run(p, "consultation", "[TEST] 오늘만 가능해요.")
    if same:
        assert result.cards[0].payload["slots"] == [candidate(TODAY)]
    else:
        assert result.needs_info and not result.cards


def test_no_date_keeps_ordinary_search(p):
    upcoming = [candidate(TODAY + timedelta(days=i)) for i in (1, 2, 3)]
    p.schedule.consult_slots.return_value = upcoming
    result, = run(p, "consultation", "[TEST] 가능한 상담 시간을 알려 주세요.")
    assert result.cards[0].payload["slots"] == upcoming


def test_bad_tool_arguments_remain_errors(p):
    box = Toolbox(p, EVENT, WorkItem(1, "consultation"), {})
    with pytest.raises(ValueError):
        box.call("consult_slots", {"date": str(TODAY + timedelta(days=15))})
    p.schedule.consult_slots.assert_not_called()


@pytest.mark.parametrize("label", ["2월 30일", "02/30", "2027-02-30", f"{TODAY} {'월화수목금토일'[(TODAY.weekday()+1)%7]}요일"])
def test_unusable_calendar_day_does_not_expand_search(p, label):
    result, = run(p, "consultation", f"[TEST] {label}에만 면담이 가능해요.")
    p.schedule.consult_slots.assert_not_called()
    assert result.needs_info and not result.cards and not result.holds and not result.reports


def test_only_the_quoted_replacement_day_is_used(p):
    first, replacement = TODAY + timedelta(days=2), TODAY + timedelta(days=5)
    quote = f"{replacement.month}월 {replacement.day}일"
    body = f"[TEST] {first.month}월 {first.day}일 대신 {quote}에 방문하겠습니다."
    model = Mock()
    model.json.return_value = dict(items=[dict(quote=body, work_type="consultation", slot_quote=quote)])
    p.schedule.consult_slots.return_value = [candidate(first), candidate(replacement)]
    result, = run(p, "consultation", body, supervisor=model)
    assert p.schedule.consult_slots.call_args.args[-2] == replacement
    assert result.cards[0].payload["slots"] == [candidate(replacement)]


def test_handoff_keeps_the_quoted_replacement_date(p):
    from tests.unit.test_fx_fail_intent import EVENT as parent_request, submit

    old, new = (parent_request.scope.today + timedelta(days=i) for i in (2, 5))
    body = f"[TEST] {old} 대신 {new}에 만날 수 있을까요?"
    proposal = dict(work_type="inquiry", quote=body, slot_quote=str(new))
    p.schedule.consult_slots.return_value = [candidate(old), candidate(new)]
    results, _ = submit(p, body, items=[proposal], handoff=dict(needed="consultation", quote=body))
    assert p.schedule.consult_slots.call_args.args[-2] == new
    assert results[-1].cards[0].payload["slots"] == [candidate(new)]
    p.cards.save_card.assert_not_called()


def test_partial_quote_cannot_drop_a_year(p):
    day = TODAY + timedelta(days=3)
    quote = f"{day.month}월 {day.day}일"
    body = f"[TEST] {day.year - 4}년 {quote}에 방문 신청합니다."
    model = Mock()
    model.json.return_value = dict(items=[dict(work_type="consultation", quote=body, slot_quote=quote)])
    result, = run(p, "consultation", body, supervisor=model)
    p.schedule.consult_slots.assert_not_called()
    assert result.needs_info and not result.cards


def test_uncertain_request_keeps_hold_and_uses_latest_day(p):
    day = TODAY + timedelta(days=3)
    msg = Dialogue([dict(body=f"[TEST] {TODAY} 상담이 가능할까요?"), dict(body=f"대신 {day}로 신청합니다.")])
    model = Mock()
    model.json.return_value = dict(risk_level="uncertain")
    p.schedule.consult_slots.return_value = [candidate(day)]
    result, = run(p, "consultation", msg, supervisor=model)
    assert [h.code for h in result.holds] == ["H6"]
    assert p.schedule.consult_slots.call_args.args[-2] == day
    assert result.cards[0].payload["slots"] == [candidate(day)]


@pytest.mark.parametrize("wish,offset", [
    ({"date_from": 5, "date_to": 5}, 5), ({}, 0), ({"weekdays": [1, 2, 3, 4]}, 0), ({"except_dates": [2]}, 0),
    ({"date_from": 15, "date_to": 15}, None),
])
@pytest.mark.parametrize("text", ["{}은 안 되고 다른 날은 돼요.", "아이가 {}에 다쳐서 상담하고 싶어요.", "{} 빼고 아무 때나요."])
def test_the_day_the_ai_read_wins_over_the_first_written_day(p, wish, offset, text):
    def day(n):
        return str(TODAY + timedelta(days=n))

    read = {k: [day(n) for n in v] if k == "except_dates" else day(v) if k.startswith("date_") else v for k, v in wish.items()}
    p.schedule.read_wish.side_effect = lambda *_: read
    p.schedule.consult_slots.return_value = [candidate(TODAY + timedelta(days=offset or 0))]
    result, = run(p, "consultation", f"[TEST] {text.format(day(2))}")
    assert p.schedule.read_wish.call_count == 1
    if offset is None:
        assert result.needs_info and not p.schedule.consult_slots.called
    else:
        call, = p.schedule.consult_slots.call_args_list
        assert call.args[-2] == TODAY + timedelta(days=offset) and call.kwargs["wish"] == read and result.cards


@pytest.mark.parametrize("first,last", [("2027-02-08", "2027-02-08"), ("2027-02-08", "2027-02-09")])
def test_a_wish_after_the_two_week_window_is_asked_back_with_the_reason(p, first, last):
    """두 주 뒤 날짜를 바란 상담에 까닭 없이 이번 주 시간만 보여 주지 않는다."""
    p.schedule.read_wish.side_effect = lambda *_: dict(date_from=first, date_to=last, part_of_day="pm")
    p.schedule.consult_slots.return_value = []
    event = replace(EVENT, request_type="consultation", scope=replace(EVENT.scope, today=date(2026, 12, 30)))
    result, = dispatch(event, p, Claim(uuid4(), 1), body="[TEST] 2월 8일 오후에 상담하고 싶어요.",
                       lease_until=datetime.max.replace(tzinfo=timezone.utc))
    assert result.needs_info == ("상담은 오늘부터 14일 안의 날짜로 잡을 수 있어요. 그 안에서 가능한 날짜를 알려 주세요.",)
    assert not result.cards


@pytest.mark.parametrize("text,asks", [
    ("12월 29일 수요일 오후요", True), ("12/29(수) 오후요", True),
    ("12월 29일 화요일 오후요", False), ("12월 30일은 안 되고 화요일 오후요", False),
])
def test_a_date_that_does_not_match_its_weekday_is_asked_back_even_with_ai(p, text, asks):
    today, tuesday = date(2026, 12, 28), date(2026, 12, 29)
    wish = dict(date_from=str(tuesday), date_to=str(tuesday), part_of_day="pm")
    p.schedule.read_wish.side_effect = lambda *_: wish
    p.schedule.consult_slots.return_value = [candidate(tuesday)]
    event = replace(EVENT, request_type="consultation", scope=replace(EVENT.scope, today=today))
    result, = dispatch(event, p, Claim(uuid4(), 1), body=f"[TEST] 상담하고 싶어요. {text}",
                       lease_until=datetime.max.replace(tzinfo=timezone.utc))
    if asks:
        assert result.needs_info == ("날짜와 시간을 정확히 읽지 못했어요. 원하시는 날짜와 시간을 함께 알려 주세요.",) and not p.schedule.consult_slots.called
    else:
        call, = p.schedule.consult_slots.call_args_list
        assert call.args[-2] == tuesday and call.kwargs["wish"] == wish and result.cards
