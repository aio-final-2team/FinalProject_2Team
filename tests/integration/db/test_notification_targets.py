"""[TEST] 실제 SQL 목록·읽음도 옛 대상과 현재 보호자 연결을 확인해요."""
from uuid import uuid4

from sqlalchemy import text

from app.core import users
from app.core.db import transaction
from app.mock import seed
from app.modules.notifications import notifications


def test_legacy_targets_in_list_and_read(seeded_db):
    parent = users.get_user(seed.PARENT)
    with transaction() as c:
        params = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, teacher=seed.TEACHER,
                      parent=seed.PARENT, mid=uuid4(), nid=uuid4(), input=uuid4())
        c.execute(text("""INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,author_id)
            VALUES (:input,:org,:room,'2026-12-10',:teacher)"""), params)
        c.execute(text("""INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,confirmed_by,confirmed_at)
            VALUES (:nid,:org,:input,:child,'2026-12-10','sent',:teacher,now())"""), params)
        c.execute(text("""INSERT INTO class_meetups(id,org_id,classroom_id,organizer_id,title,place,status)
            VALUES (:mid,:org,:room,:parent,'[TEST] 취소 모임','[TEST] 공원','cancelled')"""), params)
        event = c.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
            VALUES (:org,'system','class_meetup_cancelled',jsonb_build_object('meetup_id',CAST(:mid AS text))) RETURNING id"""), params)
        for kind, subject, key in [('note_corrected', params['nid'], str(uuid4())),
                                   ('class_meetup_cancelled', None, f'event:{event}:{seed.PARENT}')]:
            c.execute(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,subject_type,subject_id)
                VALUES (:org,:parent,:kind,'[TEST] 옛 알림',:key,:st,:subject)"""),
                dict(params, kind=kind, key=key, st='daily_note' if subject else None, subject=subject))
    items = notifications.listing(parent, 1, 100, '-created_at')['items']
    old = next(n for n in items if n['kind'] == 'class_meetup_cancelled')
    assert old['target'] == dict(kind='class_meetup', id=params['mid'], classroom_id=seed.CLASS_STAR, child_id=seed.CHILD)
    assert notifications.read(parent, old['id'])['target'] == old['target']
    note = next(n for n in items if n['kind'] == 'note_corrected')
    assert str(note['target']['note_date']) == '2026-12-10'
    with transaction() as c:
        c.execute(text('DELETE FROM child_guardians WHERE user_id=:parent AND child_id=:child'), params)
    items = notifications.listing(parent, 1, 100, '-created_at')['items']
    assert all(n['target'] == dict(kind='unavailable') for n in items if n['id'] in (old['id'], note['id']))
