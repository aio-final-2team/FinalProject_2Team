"""[TEST] 바꾼 희망과 확인 필요 상태를 실제 저장 이력·후보에 함께 남겨요."""
import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.consultations import slot_audit, slots
from tests.integration.api.helpers import BASE
from tests.integration.api.test_consultations import book, choose
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_consultations import auth
from tests.integration.db.test_fx_fail_preferred import future
from tests.integration.db.test_fx_fail_replies import request, split
from tests.fake_supervisor import install_preference


def create(engine, monkeypatch, *, body="[TEST] 상담 부탁해요"):
    from app import backend
    from app.modules.consultations import cancellation
    monkeypatch.setattr(backend, "consultation_cancellation", cancellation)
    day = str(future(4))
    state = {body: dict(date_from=day, date_to=day, before='16:00')}
    install_preference(monkeypatch, state)
    rid = request(engine, body, kind='consultation')
    run(engine, rid, split(body, kind='consultation'))
    return rid, state


def wish(engine, rid):
    with engine.connect() as conn:
        return slot_audit.saved_wish(conn, seed.ORG, rid)


def change(client, rid, body):
    response = client.post(f'{BASE}/requests/{rid}/slot-choices', headers=auth(seed.PARENT),
                           json=dict(none_fit=True, preferred_times=body))
    assert response.status_code == 200, response.text
    return response


def reply(state, body, *, calendar=None, time=None, answer=None):
    state[body] = answer if answer is not None else {'revision': 'change', 'wishes': [
        {'calendar': {'from': 0} if calendar is None else calendar,
         'time': {'from': 0} if time is None else time}]}


def test_two_changes_then_parent_reschedule_keep_the_last_time(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    reply(state, '[TEST] 17시 이후로 바꿀게요', time={'after': '17:00'})
    change(db_client, rid, '[TEST] 17시 이후로 바꿀게요')
    assert wish(seeded_db, rid)['after'] == '17:00' and 'before' not in wish(seeded_db, rid)
    day = str(future(8))
    reply(state, '[TEST] 다른 날로 바꿀게요', calendar=dict(date_from=day, date_to=day))
    change(db_client, rid, '[TEST] 다른 날로 바꿀게요')
    assert wish(seeded_db, rid) == dict(date_from=day, date_to=day, after='17:00')
    view = db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT)).json()
    slot = view['consultation']['slots'][0]
    assert choose(db_client, auth(seed.PARENT), rid, [slot]).status_code == 200
    with seeded_db.connect() as conn:
        card = conn.execute(text('SELECT c.id,c.version FROM cards c JOIN consultation_slots s ON s.card_id=c.id WHERE s.id=:id'),
                            dict(id=slot['id'])).one()
    booked = book(db_client, auth(seed.TEACHER), card.id, slot, version=card.version)
    assert booked.status_code == 200, booked.text
    response = db_client.post(f"{BASE}/consultations/{booked.json()['booking']['id']}/cancel", headers=auth(seed.PARENT),
                              json=dict(reason='[TEST] 다른 날로 다시 잡고 싶어요', reschedule=True))
    assert response.status_code == 200, response.text
    assert wish(seeded_db, rid) == dict(date_from=day, date_to=day, after='17:00')  # 이유는 읽지 않고 마지막 희망으로 다시 찾아요(API 3.70)


def test_unread_change_is_saved_and_does_not_make_candidates(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    reply(state, '[TEST] 그날로 바꿀게요', answer={'revision': 'unclear'})
    result = change(db_client, rid, '[TEST] 그날로 바꿀게요')
    assert result.json()['slots'] == []
    assert wish(seeded_db, rid) == {'invalid_date': True}
    assert db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT)).json()['request']['status'] == 'needs_info'


def test_failed_revision_cannot_revive_an_older_time(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    reply(state, '[TEST] 그날로 바꿀게요', answer={'revision': 'unclear'})
    assert change(db_client, rid, '[TEST] 그날로 바꿀게요').json()['slots'] == []
    day = str(future(8))
    reply(state, '[TEST] 날짜만 새로요', calendar=dict(date_from=day, date_to=day))
    assert change(db_client, rid, '[TEST] 날짜만 새로요').json()['slots'] == []
    assert wish(seeded_db, rid) == {'invalid_date': True}
    reply(state, '[TEST] 새 날짜 17시 이후요', calendar=dict(date_from=day, date_to=day), time={'after': '17:00'})
    assert change(db_client, rid, '[TEST] 새 날짜 17시 이후요').json()['slots']
    assert wish(seeded_db, rid) == dict(date_from=day, date_to=day, after='17:00')


def test_ambiguous_change_keeps_the_original_text_and_history_on_both_screens(db_client, seeded_db, monkeypatch):
    first = '[TEST] 1월 6일 16시 이전이나 7일 15시 이후에 상담하고 싶어요'
    rid, state = create(seeded_db, monkeypatch, body=first)
    reply(state, '[TEST] 8일로 바꿀게요', answer={'revision': 'unclear'})
    change(db_client, rid, '[TEST] 8일로 바꿀게요')
    for user in (seed.PARENT, seed.TEACHER):
        view = db_client.get(f'{BASE}/requests/{rid}', headers=auth(user)).json()
        assert any(row['body'] == first and row['sender_role'] == 'parent' for row in view['messages'])
        assert view['consultation']['slots'] == []
        assert view['consultation']['question'] == '날짜와 시간을 정확히 읽지 못했어요. 원하시는 날짜와 시간을 함께 알려 주세요.'
        assert [row['text'] for row in view['consultation']['wishes']] == ['[TEST] 8일로 바꿀게요']
    assert wish(seeded_db, rid) == {'invalid_date': True}


def test_keep_plan_uses_saved_conditions_and_still_offers_candidates(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    original = wish(seeded_db, rid)
    reply(state, '[TEST] 병원 일정이 생겨 다른 시간으로 부탁드려요', answer={'revision': 'keep'})
    result = change(db_client, rid, '[TEST] 병원 일정이 생겨 다른 시간으로 부탁드려요')
    assert result.json()['slots']
    assert wish(seeded_db, rid) == original


def test_excluding_days_keeps_the_original_span_and_skips_excluded_slots(db_client, seeded_db, monkeypatch):
    from datetime import datetime, timedelta
    from app.core.schedule import KST, working_day
    cursor = future(2)
    while not all(working_day(cursor + timedelta(days=n)) for n in range(3)):
        cursor += timedelta(days=1)
    first_day, middle_day, last_day = (cursor + timedelta(days=n) for n in range(3))
    rid, state = create(seeded_db, monkeypatch, body='[TEST] 다음 주 여러 날 사이에 상담 부탁해요')
    span = dict(date_from=str(first_day), date_to=str(last_day))
    reply(state, '[TEST] 이 기간으로 할게요', calendar=span, time={})
    change(db_client, rid, '[TEST] 이 기간으로 할게요')
    assert wish(seeded_db, rid) == span
    reply(state, '[TEST] 가운데 날은 안 돼요', answer={
        'revision': 'change', 'exclude': [{'calendar': {'date_from': str(middle_day), 'date_to': str(middle_day)}}]})
    change(db_client, rid, '[TEST] 가운데 날은 안 돼요')
    assert wish(seeded_db, rid) == dict(date_from=str(first_day), date_to=str(last_day), except_dates=[str(middle_day)])
    mid_offered = db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT)).json()['consultation']['slots']
    assert mid_offered and {datetime.fromisoformat(row['period']['start']).astimezone(KST).date() for row in mid_offered} <= {first_day, last_day}
    reply(state, '[TEST] 첫날도 안 돼요', answer={
        'revision': 'change', 'exclude': [{'calendar': {'date_from': str(first_day), 'date_to': str(first_day)}}]})
    change(db_client, rid, '[TEST] 첫날도 안 돼요')
    assert wish(seeded_db, rid) == dict(date_from=str(last_day), date_to=str(last_day))
    view = db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT)).json()
    offered = view['consultation']['slots']
    assert offered and {datetime.fromisoformat(row['period']['start']).astimezone(KST).date() for row in offered} == {last_day}


@pytest.mark.parametrize('written_iso', ['2026-12-30T23:58:00+09:00', '2026-12-30T14:58:00+00:00'])
def test_followup_after_midnight_keeps_the_original_written_day(seeded_db, monkeypatch, written_iso):
    from datetime import datetime
    from app.core.schedule import KST
    from app.modules.consultations import ports
    from app.modules.orchestration.interfaces import Scope
    from app.modules.requests import commands
    from tests.integration.db.test_carry_unsplit import _start

    written = datetime.fromisoformat(written_iso)
    current = datetime(2026, 12, 31, 0, 2, tzinfo=KST)
    body = '[TEST] 내일 오후에 상담 부탁드려요'
    rid = _start(seeded_db, body, sent_at=written)
    run(seeded_db, rid, split(body, kind='consultation'))
    with seeded_db.begin() as conn:
        dispatch = conn.scalar(text("""SELECT id FROM agent_dispatch
            WHERE incident_id=:rid AND work_type='consultation' AND seq IS NOT NULL"""), dict(rid=rid))
        made = commands.create_followup(conn, seed.ORG, dispatch, seed.TEACHER)
        req = commands.get_request(conn, seed.ORG, made)
        assert req['created_at'] == written
        assert commands.messages(conn, seed.ORG, made)[0]['created_at'] == written

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current.astimezone(tz) if tz else current.replace(tzinfo=None)

    monkeypatch.setattr(ports, 'datetime', Clock)
    expected = dict(date_from='2026-12-31', date_to='2026-12-31', part_of_day='pm')
    calls = install_preference(monkeypatch, {body: expected})
    scope = Scope(seed.ORG, seed.CLASS_STAR, seed.TEACHER, current.date(),
                  teacher_id=seed.TEACHER, child_id=seed.CHILD, guardian_id=seed.PARENT)
    assert ports.read_wish(seed.ORG, scope, current.date(), made) == expected
    assert calls[0]['today'] == '2026-12-31 (목)'
    assert calls[0]['written_on'] == '2026-12-30 (수)'
    assert calls[0]['written_fragments'] == [dict(text=body, written_on='2026-12-30 (수)')]
