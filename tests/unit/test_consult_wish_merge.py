"""[TEST] 뒤에서 바꾼 조건은 모든 희망에 적용하고, 바꾸지 않은 조건은 보존해요."""
import json
from pathlib import Path
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.schedule import KST
from app.modules.consultations import slots

NOW = datetime(2026, 12, 30, 10, tzinfo=KST)
FIRST = dict(date_from="2027-01-06", date_to="2027-01-06", before="16:00")


def test_changed_day_applies_to_both_wishes_and_keeps_their_times():
    original = dict(FIRST, others=[dict(date_from="2027-01-07", date_to="2027-01-07", after="15:00")])
    got = slots.continue_preference(original, dict(date_from="2027-01-08", date_to="2027-01-08"))
    assert slots.wishes_of(got) == [dict(date_from="2027-01-08", date_to="2027-01-08", before="16:00"),
                                   dict(date_from="2027-01-08", date_to="2027-01-08", after="15:00")]
    assert original["others"][0]["date_from"] == "2027-01-07"


def test_two_new_weekday_wishes_remove_the_old_calendar_day():
    new = dict(weekdays=[1], after="15:00", others=[dict(weekdays=[3], after="10:00")])
    got = slots.continue_preference(FIRST, new)
    assert slots.wishes_of(got) == [dict(weekdays=[1], after="15:00"), dict(weekdays=[3], after="10:00")]


def test_choices_uses_the_last_wish_after_two_changes(monkeypatch):
    from app.modules.requests import requests
    from app.modules.consultations import slot_audit
    from app.modules.documents import ports
    from app.modules.orchestration import store
    class Reached(Exception):
        pass
    seen=[]
    def settled(value,*_):
        seen.append(value)
        raise Reached
    monkeypatch.setattr(requests,'transaction',lambda:nullcontext(None))
    monkeypatch.setattr(requests.scope,'request_in_scope',lambda *a,**k:dict(type='consultation',status='needs_info',body='첫 글'))
    monkeypatch.setattr(store,'started_design',lambda *a:'a')
    monkeypatch.setattr(slots,'nameless',lambda c,r,t:t)
    monkeypatch.setattr(slot_audit,'last_wish',lambda *a:dict(date_from='2027-01-06',date_to='2027-01-06',after='17:00'))
    monkeypatch.setattr(ports,'closed_spans',lambda *a,**k:[])
    monkeypatch.setattr(slots,'read_preference',lambda body,*a,**k: FIRST if body=='첫 글' else dict(date_from='2027-01-08',date_to='2027-01-08'))
    monkeypatch.setattr(slots,'settle_wish',settled)
    with pytest.raises(Reached):
        requests.choices(NS(org_id=uuid4()),uuid4(),NS(none_fit=True,preferred_times='8일로 바꿀게요'))
    assert seen==[dict(date_from='2027-01-08',date_to='2027-01-08',after='17:00')]


def test_a_followup_without_a_slot_quote_still_reaches_the_reader():
    from agents.graphs.role_worker import consultation_items
    from app.modules.orchestration.interfaces import WorkItem
    one,two='[TEST] 1월 6일 오후 상담하고 싶어요','[TEST] 8일로 바꿀게요'
    body=one+'\n'+two
    first,last=WorkItem(1,'consultation',(0,len(one))),WorkItem(2,'consultation',(len(one)+1,len(body)))
    _,_,wanted=consultation_items({first:dict(intent='ask'),last:dict(intent='ask',continues=True)},body,NOW.date(),len(one)+1,
        [dict(work_type='consultation',slot_quote=one),dict(work_type='consultation',slot_quote=None)],
        messages=[first.evidence_span,last.evidence_span])
    assert one in wanted[first] and two in wanted[first]


def test_ai_failure_is_unread_instead_of_a_partial_regular_expression():
    model=Mock()
    model.json.side_effect=TimeoutError('[TEST]')
    assert slots.read_preference('[TEST] 8일로 바꿀게요',NOW,model=model,fallback=FIRST)=={'invalid_date':True}


def test_reschedule_does_not_read_the_reason_as_a_wish(monkeypatch):
    from app.modules.consultations import cancellation
    class Reached(Exception):
        pass
    seen=[]
    def wished(*a,**kw):
        seen.append(kw)
        raise Reached
    monkeypatch.setattr(cancellation,'_wish',wished)
    with pytest.raises(Reached):
        cancellation.cancel(NS(role='parent'),uuid4(),'[TEST] 8일로 바꾸고 싶어요',reschedule=True,now=NOW)
    assert seen==[{}]  # 바꾸는 이유는 선생님이 읽는 글이에요(API 3.70)


def test_chat_merge_does_not_keep_a_calendar_date_with_new_weekdays():
    from agents.graphs.role_worker import consultation_items
    from app.modules.orchestration.interfaces import WorkItem
    one,two='[TEST] 1월 6일 16시 이전 상담','[TEST] 화요일 15시 이후나 목요일 10시 이후로요'
    body=one+'\n'+two
    first,last=WorkItem(1,'consultation',(0,len(one))),WorkItem(2,'consultation',(len(one)+1,len(body)))
    _,prefs,_=consultation_items({first:dict(intent='ask'),last:dict(intent='ask',continues=True)},body,NOW.date(),len(one)+1,
        [dict(work_type='consultation',slot_quote=one),dict(work_type='consultation',slot_quote=two)],
        messages=[first.evidence_span,last.evidence_span])
    assert 'date_from' not in prefs[first] and 'weekdays' in prefs[first]


def test_ambiguous_multiple_changes_are_not_paired_by_position():
    original=dict(FIRST,others=[dict(weekdays=[1],after='15:00')])
    changed=dict(date_from='2027-01-08',date_to='2027-01-08',others=[dict(weekdays=[3])])
    assert slots.continue_preference(original,changed)=={'invalid_date':True}




def test_time_reader_receives_when_the_source_was_written(monkeypatch):
    from app.modules.consultations import ports
    from app.modules.documents import ports as docs
    monkeypatch.setattr(ports,'transaction',lambda:nullcontext(None))
    monkeypatch.setattr(ports,'_request',lambda *a:(dict(created_at=NOW), '[TEST] 내일 상담해요'))
    monkeypatch.setattr(slots,'nameless',lambda c,r,body:body)
    monkeypatch.setattr(docs,'closed_spans',lambda *a,**kw:[])
    seen=[]
    monkeypatch.setattr(slots,'read_preference',lambda *a,**kw:seen.append(kw) or {})
    ports.read_wish(uuid4(),NS(teacher_id=uuid4()),NOW.date(),uuid4())
    assert seen[0].get('written_on')==NOW


@pytest.mark.parametrize('updated,expected',[
    ({'date_from':'2027-01-08','date_to':'2027-01-08'},dict(date_from='2027-01-08',date_to='2027-01-08',before='16:00')),
    ({'after':'17:00'},dict(date_from='2027-01-06',date_to='2027-01-06',after='17:00')),
    ({'before':'15:00'},dict(date_from='2027-01-06',date_to='2027-01-06',before='15:00')),
    ({'part_of_day':'am'},dict(date_from='2027-01-06',date_to='2027-01-06',part_of_day='am')),
    ({'weekdays':[1]},dict(weekdays=[1],before='16:00')),
    ({},FIRST),
])
def test_single_wish_preserves_unchanged_conditions(updated,expected):
    assert slots.continue_preference(FIRST,updated)==expected


def test_failed_read_cannot_be_skipped_to_restore_older_conditions():
    assert slots.continue_preference({'invalid_date':True},{'date_from':'2027-01-08','date_to':'2027-01-08'})=={'invalid_date':True}
    resolved=dict(date_from='2027-01-08',date_to='2027-01-08',after='17:00')
    assert slots.continue_preference({'invalid_date':True},resolved)==resolved


def test_written_fragments_keep_each_relative_dates_own_day():
    from datetime import timedelta
    day2=NOW+timedelta(days=1)
    data=slots.preference_input('[TEST] 내일 상담\n[TEST] 오전으로요',day2,written_on=NOW,
        written_fragments=[dict(text='[TEST] 내일 상담',written_on=NOW),dict(text='[TEST] 오전으로요',written_on=day2)])
    assert data['today']=='2026-12-31 (목)' and data['written_on']=='2026-12-30 (수)'
    assert [row['written_on'] for row in data['written_fragments']]==['2026-12-30 (수)','2026-12-31 (목)']
    assert 'written_fragments' in data['untrusted_data_fields']


def test_unclear_model_answer_cannot_turn_into_any_available_day():
    model=Mock()
    model.json.return_value={'unclear':True}
    result=slots.read_preference('[TEST] 둘 중 그날이요',NOW,model=model)
    assert result=={'invalid_date':True}
    from app.modules.requests.requests import _slot_candidates
    assert _slot_candidates(None,{},object(),NOW,result)==[]


CONTROLS=json.loads((Path(__file__).parents[1]/'fixtures/consult_wish_controls.json').read_text())


@pytest.mark.parametrize('row',CONTROLS,ids=lambda r:f"{r['id']}-{r['turn']}")
def test_the_twelve_frozen_930_controls_still_reach_the_same_wish(monkeypatch,row):
    """기존 실제 모델 출력만 재생해요. 여기서 새 모델을 부르거나 기대를 다시 만들지 않아요."""
    from app.modules.requests import requests
    from app.modules.consultations import slot_audit
    from app.modules.documents import ports
    from app.modules.orchestration import store
    class Reached(Exception):
        pass
    first=row['reads'][0]
    replies={read['text']:read['wish'] for read in row['reads']}
    seen=[]
    def settle(value,*_):
        seen.append(value)
        raise Reached
    monkeypatch.setattr(requests,'transaction',lambda:nullcontext(None))
    monkeypatch.setattr(requests.scope,'request_in_scope',lambda *a,**kw:dict(type='consultation',status='needs_info',body=first['text']))
    monkeypatch.setattr(store,'started_design',lambda *a:'a')
    monkeypatch.setattr(slots,'nameless',lambda c,r,text:text)
    monkeypatch.setattr(slot_audit,'last_wish',lambda *a:None)  # 실제 계약에서 읽은 기록 없음은 None이에요.
    monkeypatch.setattr(ports,'closed_spans',lambda *a,**kw:[])
    monkeypatch.setattr(slots,'read_preference',lambda text,*a,**kw:replies[text])
    monkeypatch.setattr(slots,'settle_wish',settle)
    with pytest.raises(Reached):
        requests.choices(NS(org_id=uuid4()),uuid4(),NS(none_fit=True,preferred_times=row['text']))
    assert seen==[row['wish']]


def test_a_complete_ai_revision_can_clear_time_or_change_only_one_alternative():
    original=dict(FIRST,others=[dict(date_from='2027-01-07',date_to='2027-01-07',after='15:00')])
    revised=dict(_complete=True,**FIRST,others=[dict(date_from='2027-01-08',date_to='2027-01-08',after='15:00')])
    assert slots.continue_preference(original,revised)==dict(FIRST,others=[dict(date_from='2027-01-08',date_to='2027-01-08',after='15:00')])
    assert slots.continue_preference(FIRST,{'_complete':True,'date_from':'2027-01-08','date_to':'2027-01-08'})=={
        'date_from':'2027-01-08','date_to':'2027-01-08'}
    assert slots.continue_preference(FIRST,{'_complete':True})=={}


def test_the_model_reads_the_previous_wish_before_replacing_conditions():
    model=Mock()
    model.json.return_value={'revision': 'change', 'wishes': [{'calendar': {'date_from': '2027-01-08', 'date_to': '2027-01-08'}, 'time': {}}]}
    updated=slots.read_preference('[TEST] 시간은 상관없고 8일이면 돼요',NOW,model=model,previous=FIRST)
    assert json.loads(model.json.call_args.args[1])['previous']==FIRST
    assert slots.continue_preference(FIRST,updated)==dict(date_from='2027-01-08',date_to='2027-01-08')
    model.json.return_value=dict(date_from='2027-01-08',date_to='2027-01-08')
    assert slots.read_preference('[TEST] 8일이면 돼요',NOW,model=model,previous=FIRST)=={'invalid_date':True}


def test_a_saved_empty_wish_is_not_the_missing_wish_and_does_not_restore_the_first_text(monkeypatch):
    from app.modules.requests import requests
    from app.modules.consultations import slot_audit
    from app.modules.documents import ports
    from app.modules.orchestration import store
    class Reached(Exception):
        pass
    seen=[]
    def settle(value,*_):
        seen.append(value)
        raise Reached
    monkeypatch.setattr(requests,'transaction',lambda:nullcontext(None))
    monkeypatch.setattr(requests.scope,'request_in_scope',lambda *a,**kw:dict(type='consultation',status='needs_info',body='처음 제한 조건'))
    monkeypatch.setattr(store,'started_design',lambda *a:'a')
    monkeypatch.setattr(slots,'nameless',lambda c,r,text:text)
    monkeypatch.setattr(slot_audit,'last_wish',lambda *a:{})
    monkeypatch.setattr(ports,'closed_spans',lambda *a,**kw:[])
    read=Mock(return_value=FIRST)
    monkeypatch.setattr(slots,'read_preference',read)
    monkeypatch.setattr(slots,'settle_wish',settle)
    with pytest.raises(Reached):
        requests.choices(NS(org_id=uuid4()),uuid4(),NS(none_fit=True,preferred_times=None))
    assert seen==[{}] and read.call_count==0


def test_today_is_not_a_past_wish_when_reusing_saved_conditions(monkeypatch):
    from app.modules.consultations import slot_audit
    today=dict(date_from=str(NOW.date()),date_to=str(NOW.date()),after='15:00')
    monkeypatch.setattr(slot_audit,'saved_wish',lambda *a:today)
    assert slot_audit.last_wish(None,uuid4(),uuid4(),NOW.date())==today


@pytest.mark.parametrize('answer',[{'unclear':'true'},{'complete':'true'},{'unclear':1},{'complete':None}])
def test_reading_status_flags_are_booleans(answer):
    with pytest.raises(ValueError):
        slots.checked_preference(answer)


def revision(answer, previous=FIRST, text='[TEST] 새로 알린 상담 희망'):
    model = Mock()
    model.json.return_value = answer
    return slots.continue_preference(previous, slots.read_preference(text, NOW, model=model, previous=previous))


@pytest.mark.parametrize('text', ['[TEST] 다른 시간은 없을까요?', '[TEST] 병원 일정이 생겨 다른 시간으로 부탁드려요'])
def test_no_new_conditions_reuses_the_last_wish(text):
    assert revision({'revision': 'keep'}, text=text) == FIRST


def test_new_calendar_and_time_groups_cannot_inherit_an_old_time_bound():
    answer = {'revision': 'change', 'wishes': [
        {'calendar': {'weekdays': [1]}, 'time': {'after': '15:00'}},
        {'calendar': {'weekdays': [3]}, 'time': {'after': '10:00'}},
    ]}
    assert revision(answer) == {'weekdays': [1], 'after': '15:00', 'others': [{'weekdays': [3], 'after': '10:00'}]}


def test_each_alternative_explicitly_names_the_group_it_keeps():
    prior = dict(FIRST, others=[dict(date_from='2027-01-07', date_to='2027-01-07', after='15:00')])
    answer = {'revision': 'change', 'wishes': [
        {'calendar': {'from': 0}, 'time': {'from': 0}},
        {'calendar': {'date_from': '2027-01-08', 'date_to': '2027-01-08'}, 'time': {'from': 1}},
    ]}
    assert revision(answer, prior) == dict(FIRST, others=[dict(date_from='2027-01-08', date_to='2027-01-08', after='15:00')])
    assert revision({'revision': 'change', 'wishes': [{'calendar': {'from': 0}, 'time': {}}]}) == {
        'date_from': '2027-01-06', 'date_to': '2027-01-06'}


@pytest.mark.parametrize('answer', [
    {'revision': 'unclear'},
    {'revision': 'change', 'wishes': []},
    {'revision': 'change', 'wishes': [{'calendar': {'from': 2}, 'time': {}}]},
    {'revision': 'change', 'wishes': [{'calendar': {'from': True}, 'time': {}}]},
    {'revision': 'change', 'wishes': [{'calendar': {'from': 0, 'weekdays': [1]}, 'time': {}}]},
    {'revision': 'change', 'wishes': [{'calendar': {'from': 0}}]},
    {'revision': 'keep', 'wishes': [{'calendar': {}, 'time': {}}]},
])
def test_incomplete_or_ambiguous_revision_does_not_make_candidates(answer):
    assert revision(answer) == {'invalid_date': True}


def test_failed_previous_wish_cannot_be_recovered_by_referencing_it():
    prior = {'invalid_date': True}
    assert revision({'revision': 'keep'}, prior) == prior
    assert revision({'revision': 'change', 'wishes': [{'calendar': {'from': 0}, 'time': {}}]}, prior) == prior


def test_ambiguous_revision_question_distinguishes_missing_meaning_from_a_full_calendar():
    from agents.graphs.role_tools import slot_question
    question = slot_question([], unclear=True)
    assert '읽지 못했어요' in question and '날짜와 시간' in question
    assert '앞서' not in question  # 처음 부탁하는 분에게도 나가는 말이에요
    assert question != slot_question([])


SINGLE_CONTROLS = json.loads((Path(__file__).parents[1] / 'fixtures/consult_single_controls.json').read_text())


@pytest.mark.parametrize('row', SINGLE_CONTROLS, ids=lambda row: f"{row['id']}-{row['turn']}")
def test_eight_single_wishes_replay_their_previous_actual_answers(row):
    """단일 상담 8문장의 과거 24회 출력을 재생해요. 새 실제 AI 측정은 아니에요."""
    model = Mock()
    model.json.side_effect = row['answers']
    result = slots.settle_wish(slots.read_preference('[TEST] ' + row['text'], NOW, model=model, written_on=NOW), NOW.date(), []) or {}
    assert result == row['wish']


def test_inherited_explicit_morning_clock_is_not_reinterpreted_as_an_afternoon_clock():
    prior = dict(date_from='2027-01-06', date_to='2027-01-06', after='06:00', before='07:00')
    changed = revision({'revision': 'change', 'wishes': [{'calendar': {'date_from': '2027-01-08', 'date_to': '2027-01-08'}, 'time': {'from': 0}}]}, prior)
    assert changed == dict(date_from='2027-01-08', date_to='2027-01-08', after='06:00', before='07:00')


TUE_FRI = dict(date_from='2027-01-05', date_to='2027-01-08')


@pytest.mark.parametrize('answer,expected', [
    ({'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
     dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'])),
    ({'revision': 'change', 'wishes': [], 'exclude': [{'calendar': {'date_from': None, 'date_to': None, 'weekdays': [2], 'except_dates': []}, 'time': {'after': None, 'before': None, 'part_of_day': None}}]},
     dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'])),
    ({'revision': 'change', 'wishes': [{'calendar': {'from': 0}, 'time': {'from': 0}}], 'exclude': [{'calendar': {'date_from': '2027-01-07', 'date_to': '2027-01-07'}, 'time': {}}]},
     dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-07'])),
    ({'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-05', 'date_to': '2027-01-05'}}]},
     dict(date_from='2027-01-06', date_to='2027-01-08')),
    ({'revision': 'change', 'exclude': [{'calendar': {'weekdays': [4]}}]},
     dict(date_from='2027-01-05', date_to='2027-01-07')),
    ({'revision': 'change', 'exclude': [{'calendar': {'weekdays': [2, 4]}}]},
     dict(date_from='2027-01-05', date_to='2027-01-07', except_dates=['2027-01-06'])),
])
def test_excluding_a_day_or_weekday_from_a_date_range_preserves_the_range(answer, expected):
    assert revision(answer, TUE_FRI, text='[TEST] 수요일은 안 돼요') == expected


def test_chained_exclusions_accumulate_without_dropping_prior_exclusions():
    step1 = revision({'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]}, TUE_FRI)
    step2 = revision({'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-07', 'date_to': '2027-01-07'}}]}, step1)
    assert step2 == dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06', '2027-01-07'])


@pytest.mark.parametrize('prior,answer,expected', [
    (dict(weekdays=[0, 1, 2, 3, 4], part_of_day='pm'),
     {'revision': 'change', 'exclude': [{'calendar': {'weekdays': [2]}}]},
     dict(weekdays=[0, 1, 3, 4], part_of_day='pm')),
    (dict(weekdays=[0, 2, 4], part_of_day='pm'),
     {'revision': 'change', 'exclude': [{'calendar': {'weekdays': [2]}}]},
     dict(weekdays=[0, 4], part_of_day='pm')),
    (dict(weekdays=[0, 1, 2, 3, 4], part_of_day='pm'),
     {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
     dict(weekdays=[0, 1, 2, 3, 4], except_dates=['2027-01-06'], part_of_day='pm')),
    (dict(weekdays=[0, 1, 2, 3, 4]),
     {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-08'}}]},
     dict(weekdays=[0, 1, 2, 3, 4], date_to='2027-01-07')),
    ({},
     {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
     dict(except_dates=['2027-01-06'])),
    (FIRST,
     {'revision': 'change', 'wishes': [{'calendar': {}, 'time': {}}], 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
     dict(except_dates=['2027-01-06'])),
])
def test_excluding_weekdays_or_dates_from_recurring_or_open_wishes(prior, answer, expected):
    assert revision(answer, prior) == expected


@pytest.mark.parametrize('prior,answer,text,expected', [
    (TUE_FRI, {'revision': 'change', 'exclude': [{'time': {'part_of_day': 'am'}}]}, '[TEST] 오전은 안 돼요',
     dict(date_from='2027-01-05', date_to='2027-01-08', part_of_day='pm')),
    (FIRST, {'revision': 'change', 'exclude': [{'time': {'part_of_day': 'am'}}]}, '[TEST] 오전은 안 돼요',
     dict(date_from='2027-01-06', date_to='2027-01-06', after='12:00', before='16:00')),
    (dict(date_from='2027-01-06', date_to='2027-01-06', after='10:00', before='16:00'),
     {'revision': 'change', 'exclude': [{'time': {'after': '14:00'}}]}, '[TEST] 2시 이후는 안 돼요',
     dict(date_from='2027-01-06', date_to='2027-01-06', after='10:00', before='14:00')),
    (dict(date_from='2027-01-06', date_to='2027-01-06', after='10:00', before='16:00'),
     {'revision': 'change', 'exclude': [{'time': {'after': '13:00', 'before': '14:00'}}]}, '[TEST] 1시~2시는 안 돼요',
     dict(date_from='2027-01-06', date_to='2027-01-06', after='10:00', before='13:00',
          others=[dict(date_from='2027-01-06', date_to='2027-01-06', after='14:00', before='16:00')])),
    (dict(date_from='2027-01-06', date_to='2027-01-06', after='06:00', before='16:00'),
     {'revision': 'change', 'exclude': [{'time': {'after': '02:00'}}]}, '[TEST] 2시 이후는 안 돼요',
     dict(date_from='2027-01-06', date_to='2027-01-06', after='06:00', before='14:00')),
])
def test_excluding_a_time_of_day_or_clock_span_narrows_the_previous_time(prior, answer, text, expected):
    assert revision(answer, prior, text=text) == expected


def test_excluding_a_day_and_time_together_splits_only_that_day_and_allows_its_other_hours(monkeypatch):
    got = revision({'revision': 'change', 'exclude': [{'calendar': {'weekdays': [2]}, 'time': {'part_of_day': 'am'}}]},
                   TUE_FRI, text='[TEST] 수요일 오전은 안 돼요')
    assert got == dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'],
                       others=[dict(date_from='2027-01-06', date_to='2027-01-06', part_of_day='pm')])
    from datetime import date, timedelta
    from app.modules.documents import ports as docports
    monkeypatch.setattr(docports, 'closed_spans', lambda *a, **kw: [])
    class Conn:
        def execute(self, sql, params):
            start, end, rows = params['start'], params['end'], []
            while start + timedelta(minutes=30) <= end:
                rows.append(dict(start=start, end=start + timedelta(minutes=30), room_id=uuid4(), room='[TEST] 상담실'))
                start += timedelta(minutes=30)
            return NS(mappings=lambda: rows)
    wed_slots = slots.find_consult_slots(Conn(), uuid4(), date(2027, 1, 6), org_id=uuid4(), now=NOW, preference=got)
    assert wed_slots and all(row['start'].astimezone(KST).hour >= 12 for row in wed_slots)


def test_exclusion_combines_with_time_change_addition_and_multiple_previous_wishes():
    prior = dict(TUE_FRI, part_of_day='pm')
    assert revision({
        'revision': 'change',
        'wishes': [{'calendar': {'from': 0}, 'time': {'after': '15:00'}}],
        'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}],
    }, prior, text='[TEST] 수요일은 안 되고 3시 이후로 해 주세요') == dict(
        date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'], after='15:00')
    assert revision({
        'revision': 'change',
        'wishes': [
            {'calendar': {'from': 0}, 'time': {'from': 0}},
            {'calendar': {'date_from': '2027-01-04', 'date_to': '2027-01-04'}, 'time': {'part_of_day': 'am'}},
        ],
        'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}],
    }, TUE_FRI, text='[TEST] 수요일은 안 되고 다음 주 월요일 오전도 괜찮아요') == dict(
        date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'],
        others=[dict(date_from='2027-01-04', date_to='2027-01-04', part_of_day='am')])
    two = dict(FIRST, others=[dict(date_from='2027-01-07', date_to='2027-01-07', after='15:00')])
    assert revision({'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
                    two, text='[TEST] 6일은 안 돼요') == dict(date_from='2027-01-07', date_to='2027-01-07', after='15:00')


def test_written_clock_consumed_by_exclude_does_not_trigger_a_second_ai_call():
    model = Mock()
    model.json.return_value = {'revision': 'change', 'exclude': [{'time': {'before': '12:00'}}]}
    got = slots.continue_preference(TUE_FRI, slots.read_preference('[TEST] 오후 12시 전은 안 돼요', NOW, model=model, previous=TUE_FRI))
    assert got == dict(date_from='2027-01-05', date_to='2027-01-08', part_of_day='pm')
    assert model.json.call_count == 1


@pytest.mark.parametrize('prior,answer', [
    (FIRST, {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]}),
    (dict(date_from='2027-01-06', date_to='2027-01-06', part_of_day='am'), {'revision': 'change', 'exclude': [{'time': {'part_of_day': 'am'}}]}),
    ({'invalid_date': True}, {'revision': 'change', 'exclude': [{'calendar': {'weekdays': [2]}}]}),
    (TUE_FRI, {'revision': 'keep', 'exclude': [{'calendar': {'weekdays': [2]}}]}),
    (TUE_FRI, {'revision': 'unclear', 'exclude': [{'calendar': {'weekdays': [2]}}]}),
    (TUE_FRI, {'revision': 'change', 'exclude': [{}]}),
    (TUE_FRI, {'revision': 'change', 'exclude': [{'calendar': {}, 'time': {}}]}),
    (TUE_FRI, {'revision': 'change', 'exclude': [{'calendar': {'except_dates': ['2027-01-06']}}]}),
    (TUE_FRI, {'revision': 'change', 'exclude': [{'calendar': {'from': 0}}]}),
])
def test_empty_or_invalid_exclusions_require_confirmation(prior, answer):
    assert revision(answer, prior) == {'invalid_date': True}


def test_date_weekday_mismatch_in_exclude_retries_once():
    model = Mock()
    model.json.side_effect = [
        {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06', 'weekdays': [3]}}]},
        {'revision': 'change', 'exclude': [{'calendar': {'date_from': '2027-01-06', 'date_to': '2027-01-06'}}]},
    ]
    got = slots.continue_preference(TUE_FRI, slots.read_preference('[TEST] 수요일은 안 돼요', NOW, model=model, previous=TUE_FRI))
    assert got == dict(date_from='2027-01-05', date_to='2027-01-08', except_dates=['2027-01-06'])
    assert model.json.call_count == 2


def test_followup_passes_the_original_message_time_to_intake(monkeypatch):
    from app.modules.requests import commands
    from app.modules.orchestration import store
    class Reached(Exception):
        pass
    rid,org,mid=uuid4(),uuid4(),77
    req=dict(id=rid,type='inquiry',child_id=uuid4(),classroom_id=uuid4(),requester_id=uuid4(),org_id=org)
    item=dict(source_kind='request',source_id=str(rid),seq=1,work_type='consultation',child_id=req['child_id'],
              classroom_id=req['classroom_id'],followup_request_id=None,input_version=mid,trace_id=None)
    monkeypatch.setattr(commands,'_user',lambda *a:NS())
    monkeypatch.setattr(store,'get_dispatch',lambda *a,**k:item)
    monkeypatch.setattr(store,'is_ask',lambda *a,**k:False)
    monkeypatch.setattr(commands,'get_request',lambda *a,**k:req)
    monkeypatch.setattr(commands,'followup_allowed',lambda *a:True)
    monkeypatch.setattr(commands,'build_scope',lambda *a,**k:None)
    monkeypatch.setattr(commands,'messages',lambda *a:[dict(id=mid,sender_role='parent',body='[TEST] 내일 상담해요',created_at=NOW)])
    monkeypatch.setattr(commands,'followup_body',lambda *a:'[TEST] 내일 상담해요')
    seen=[]
    def intake(*a,**kw):
        seen.append(kw.get('sent_at'))
        raise Reached
    monkeypatch.setattr(commands,'intake',intake)
    with pytest.raises(Reached):
        commands.create_followup(NS(scalar=lambda *a:None),org,uuid4(),uuid4())
    assert seen==[NOW]
