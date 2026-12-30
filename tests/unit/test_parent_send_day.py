"""[TEST] 새 부탁이 방금 보낸 부탁의 날을 잇는다는 AI 판단을 달력 선 안에서 옮겨요."""
from datetime import date

from app.core.parent_ask import validate


def test_1b_another_medicine_keeps_the_day_of_the_previous_request():
    day = date(2027, 1, 8)
    plan = validate({"send": {"type": "medication", "date": None, "same_time": True}}, date(2026, 12, 30),
                    text="[TEST] 약도 하나 더요", just_sent={"type": "medication", "dates": [day]})
    assert plan["send"]["date"] == day.isoformat()


def test_2d_staff_does_not_call_unknown_dates_today():
    from datetime import datetime
    from app.core.schedule import KST
    from app.core.staff_ask import care_answer
    answer = care_answer([dict(type='pickup', care_date=None, date_unclear=True,
                              care_detail={'split_date_unclear': True}, created_at=datetime.now(KST),
                              child_name='[TEST] 하늘', title='[TEST] 하원', status='received')])
    assert '하원 1건' not in answer
    assert '날짜' in answer


def test_same_time_does_not_replace_an_explicit_different_day():
    today=date(2026,12,30)
    sent={'type':'pickup','dates':[date(2027,1,8)]}
    plan=validate({'send':{'type':'medication','same_time':True,'date':'2027-01-11'}},today,just_sent=sent)
    assert plan['send']['date']=='2027-01-11'
    first=validate({'send':{'type':'medication','date':None}},today)
    assert first['send']['date'] is None and not first['send'].get('date_unclear')


def test_same_time_keeps_all_days_or_asks_when_the_day_is_unknown():
    today=date(2026,12,30)
    send={'type':'pickup','date':None,'same_time':True}
    days=[date(2027,1,8),date(2027,1,11)]
    plan=validate({'send':send},today,just_sent={'type':'medication','dates':days})
    assert plan['send']['dates']==[str(d) for d in days]
    plan=validate({'send':send},today,just_sent={'type':'medication','dates':[]})
    assert plan['send']['date_unclear']
