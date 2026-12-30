"""[TEST] 바꾼 희망과 확인 필요 상태를 실제 저장 이력·후보에 함께 남겨요."""
from sqlalchemy import text

from app.mock import seed
from app.modules.consultations import slot_audit, slots
from tests.integration.api.helpers import BASE
from tests.integration.api.test_consultations import book, choose
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_consultations import auth
from tests.integration.db.test_fx_fail_preferred import future
from tests.integration.db.test_fx_fail_replies import request, split


def create(engine, monkeypatch):
    from app import backend
    from app.modules.consultations import cancellation
    monkeypatch.setattr(backend, "consultation_cancellation", cancellation)
    day = str(future(4))
    state = {'answer': dict(date_from=day, date_to=day, before='16:00')}
    monkeypatch.setattr(slots, 'read_preference', lambda *a, **kw: state['answer'])
    body = '[TEST] 상담 부탁해요'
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


def test_two_changes_then_parent_reschedule_keep_the_last_time(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    state['answer'] = {'after': '17:00'}
    change(db_client, rid, '[TEST] 17시 이후로 바꿀게요')
    assert wish(seeded_db, rid)['after'] == '17:00' and 'before' not in wish(seeded_db, rid)
    day = str(future(8))
    state['answer'] = dict(date_from=day, date_to=day)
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
    later = str(future(10))
    state['answer'] = dict(date_from=later, date_to=later)
    response = db_client.post(f"{BASE}/consultations/{booked.json()['booking']['id']}/cancel", headers=auth(seed.PARENT),
                              json=dict(reason='[TEST] 다른 날로 다시 잡고 싶어요', reschedule=True))
    assert response.status_code == 200, response.text
    assert wish(seeded_db, rid) == dict(date_from=later, date_to=later, after='17:00')


def test_unread_change_is_saved_and_does_not_make_candidates(db_client, seeded_db, monkeypatch):
    rid, state = create(seeded_db, monkeypatch)
    state['answer'] = {'invalid_date': True}
    result = change(db_client, rid, '[TEST] 그날로 바꿀게요')
    assert result.json()['slots'] == []
    assert wish(seeded_db, rid) == {'invalid_date': True}
    assert db_client.get(f'{BASE}/requests/{rid}', headers=auth(seed.PARENT)).json()['request']['status'] == 'needs_info'
