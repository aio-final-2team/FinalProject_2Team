"""[TEST] 보낸 알림장의 준비물을 바꿀 때만 챙김 표시를 다시 받아요."""
from copy import deepcopy
from uuid import UUID

import pytest

from app.mock import store
from tests.integration.api.test_daily_notes import history_note as history_note, note_backend as note_backend


@pytest.mark.parametrize('changed', [True, False])
def test_supplies_check_follows_saved_supplies(client, parent, teacher, history_note, note_backend, changed):
    nid = history_note(store.now().date())
    if note_backend == 'mock':
        entry = store.state().notes[UUID(nid)].input_id
        store.state().note_inputs[entry].supplies = '[TEST] 물통'
    else:
        from sqlalchemy import text
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE daily_note_inputs SET supplies='[TEST] 물통' "
                                    "WHERE id=(SELECT input_id FROM daily_notes WHERE id=:id)"), {'id':UUID(nid)})
    url = f'/api/v1/daily-notes/{nid}'
    def get_note():
        return next(n for n in client.get('/api/v1/daily-notes', headers=parent,
                    params={'date':store.now().date().isoformat()}).json()['items'] if n['id'] == nid)
    def correct(note, content):
        r = client.post(url+'/correct', headers=teacher,
                        json={'version':note['version'], 'content':content, 'reason_text':'[TEST] 기록 정정'})
        assert r.status_code == 200, r.text
        return r.json()['note']
    n = get_note()
    content = deepcopy(n['content'])
    content['items'].append(dict(key='supplies', label='준비물', value='[TEST] 물통', source={'type':'teacher_input'}))
    n = correct(n, content)
    r = client.post(url+'/supplies-check', headers=parent)
    assert r.status_code == 200, r.text
    checked = r.json()['supplies_checked_at']
    content = deepcopy(n['content'])
    content['items'][0]['value'] = '[TEST] 활동만 정정'
    if changed:
        content['items'][-1]['value'] = '[TEST] 빨간 목도리'
    n = correct(n, content)
    assert n['supplies_checked_at'] == (None if changed else checked)
    assert get_note()['supplies_checked_at'] == (None if changed else checked)
    r = client.post(url+'/supplies-check', headers=parent)
    assert r.status_code == 200 and get_note()['supplies_checked_at']
