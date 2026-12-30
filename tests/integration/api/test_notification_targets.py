"""[TEST] 저장된 옛 알림도 원래 대상과 현재 권한으로 열어요."""
from datetime import date, timedelta
from uuid import uuid4
from types import SimpleNamespace

import pytest

from app.mock import notifications, seed, store
from app.mock.records import Notification


def notice(user, kind, **values):
    state = store.state()
    n = Notification(id=state.next_int(), org_id=user.org_id, recipient_id=user.id,
                     kind=kind, title='[TEST] 알림', body=None, dedupe_key=str(uuid4()), created_at=store.now(),
                     deliver_after=store.now()-timedelta(days=1), **values)
    state.notifications[n.id] = n
    return n


def target(user, n):
    return next(r for r in notifications.listing(user, 1, 100, '-created_at')['items'] if r['id'] == n.id)['target']


def test_old_note_uses_original_date_and_child():
    user = store.get_user(seed.PARENT)
    note = SimpleNamespace(id=uuid4(), org_id=user.org_id, child_id=seed.CHILD, note_date=date(2026, 12, 10), status='sent')
    store.state().notes[note.id] = note
    n = notice(user, 'note_corrected', subject_type='daily_note', subject_id=note.id)
    assert target(user, n) == dict(kind='daily_note', id=note.id, child_id=seed.CHILD, note_date=note.note_date)
    store.state().children[seed.CHILD].guardian_ids.clear()
    assert target(user, n) == dict(kind='unavailable')


@pytest.mark.parametrize('status', ['fixed', 'cancelled'])
def test_old_meetup_restores_event_and_chooses_current_child(status):
    user = store.get_user(seed.PARENT)
    mid = uuid4()
    store.state().class_meetups[mid] = dict(id=mid, org_id=user.org_id, classroom_id=seed.CLASS_STAR, status=status)
    ev = store.Event(store.state().next_int(), user.org_id, 'class_meetup_'+status, detail={'meetup_id':str(mid)})
    store.state().events.append(ev)
    n = notice(user, 'class_meetup_'+status)
    n.dedupe_key = f'event:{ev.id}:{user.id}'
    assert target(user, n) == dict(kind='class_meetup', id=mid, classroom_id=seed.CLASS_STAR, child_id=seed.CHILD)
    del store.state().class_meetups[mid]
    assert target(user, n) == dict(kind='unavailable')


def test_request_kinds_and_missing_targets():
    user = store.get_user(seed.TEACHER)
    req = next(r for r in store.state().requests.values() if r.classroom_id == seed.CLASS_STAR)
    for request_type, expected in [('pickup','care'), ('inquiry','request'), ('consultation','consultation')]:
        req.type = request_type
        n = notice(user, 'new_card', request_id=req.id)
        assert target(user, n)['kind'] == expected
        assert target(user, n)['id'] == req.id
    n = notice(user, 'new_card', request_id=uuid4())
    assert target(user, n) == dict(kind='unavailable')
    assert target(user, notice(user, 'join_requested')) == dict(kind='join_requests')


def test_org_post_target_and_http_schema(client, parent):
    user = store.get_user(seed.PARENT)
    post = dict(id=uuid4(), org_id=user.org_id, lane='org', status='published', deleted_at=None)
    store.state().feed_posts[post['id']] = post
    n = notice(user, 'org_post', subject_type='feed_post', subject_id=post['id'])
    assert target(user, n) == dict(kind='org_post', id=post['id'])
    response = client.post(f'/api/v1/notifications/{n.id}/read', headers=parent)
    assert response.status_code == 200, response.text
    assert response.json()['notification']['target']['id'] == str(post['id'])
    post['status'] = 'hidden'
    assert target(user, n) == dict(kind='unavailable')
