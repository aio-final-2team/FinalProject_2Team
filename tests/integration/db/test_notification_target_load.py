"""[TEST] 알림 수와 무관한 SQL 수와 변경 전 전체 응답을 확인해요."""
from contextlib import contextmanager
from datetime import date, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from app.core import users
from app.core.db import transaction
from app.mock import seed
from app.modules.notifications import notifications, targets
from notification_targets_reference import listing as legacy_listing


@contextmanager
def queries(engine):
    seen = []
    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)
    event.listen(engine, 'before_cursor_execute', record)
    try:
        yield seen
    finally:
        event.remove(engine, 'before_cursor_execute', record)


def add_notice(c, user, kind, **values):
    params = dict(org=user.org_id, user=user.id, kind=kind, key=str(uuid4()),
                  request=None, card=None, st=None, subject=None) | values
    return c.scalar(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,
        request_id,card_id,subject_type,subject_id,deliver_after)
        VALUES (:org,:user,:kind,'[TEST] 알림',:key,:request,:card,:st,:subject,now()-interval '1 day') RETURNING id"""), params)


@pytest.mark.parametrize('uid', [seed.PARENT, seed.TEACHER, seed.DIRECTOR])
def test_list_query_count_is_constant(seeded_db, uid):
    user = users.get_user(uid)
    with transaction() as c:
        c.execute(text('DELETE FROM notifications WHERE org_id=:org'), dict(org=seed.ORG))
        for _ in range(50):
            rid = uuid4()
            c.execute(text("""INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
                VALUES (:id,:org,:room,:child,:parent,:key,'inquiry','[TEST] 문의')"""),
                dict(id=rid, org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, parent=seed.PARENT, key=str(rid)))
            add_notice(c, user, 'needs_info', request=rid)
    counts = []
    for size in (20, 50):
        with queries(seeded_db) as sql:
            result = notifications.listing(user, 1, size, '-created_at')
        counts.append(len(sql))
        assert len(result['items']) == size
        assert result == legacy_listing(user, 1, size, '-created_at')
    print(f'[TEST] role={user.role} list SQL 20={counts[0]} 50={counts[1]}')
    assert counts == [{'parent': 4, 'teacher': 5, 'director': 3}[user.role]] * 2, f'[TEST] list SQL grows with notification count: {counts}'


def sources(c, index=0):
    """각 표에 서로 다른 실제 대상을 만들어 캐시에 같은 ID만 반복하지 않아요."""
    p = dict(org=seed.ORG, room=seed.CLASS_STAR, child=seed.CHILD, parent=seed.PARENT,
             teacher=seed.TEACHER, rid=uuid4(), cid=uuid4(), batch=uuid4(), input=uuid4(),
             note=uuid4(), meetup=uuid4(), post=uuid4(), key=str(uuid4()), day=date(2026, 12, 10)+timedelta(days=index))
    c.execute(text("""INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
        VALUES (:rid,:org,:room,:child,:parent,:key,'inquiry','[TEST] 문의')"""), p)
    c.execute(text("""INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,author_id)
        VALUES (:input,:org,:room,:day,:teacher)"""), p)
    c.execute(text("""INSERT INTO cards(id,org_id,request_id,kind,assignee_id)
        VALUES (:cid,:org,:rid,'reply_draft',:teacher)"""), p)
    c.execute(text("""INSERT INTO cards(id,org_id,subject_type,subject_id,kind)
        VALUES (:batch,:org,'daily_note_batch',:input,'daily_note')"""), p)
    c.execute(text("""INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,status,confirmed_by,confirmed_at)
        VALUES (:note,:org,:input,:child,:day,'sent',:teacher,now())"""), p)
    c.execute(text("""INSERT INTO class_meetups(id,org_id,classroom_id,organizer_id,title,place,status)
        VALUES (:meetup,:org,:room,:parent,'[TEST] 모임','[TEST] 공원','cancelled')"""), p)
    c.execute(text("""INSERT INTO feed_posts(id,org_id,lane,author_id,body)
        VALUES (:post,:org,'org',:teacher,'[TEST] 원 소식')"""), p)
    p['event'] = c.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
        VALUES (:org,'system','class_meetup_cancelled',jsonb_build_object('meetup_id',CAST(:meetup AS text))) RETURNING id"""), p)
    return p


@pytest.mark.parametrize('uid', [seed.PARENT, seed.TEACHER, seed.DIRECTOR])
def test_mixed_list_and_read_query_bounds(seeded_db, uid):
    user = users.get_user(uid)
    with transaction() as c:
        c.execute(text('DELETE FROM notifications WHERE org_id=:org'), dict(org=seed.ORG))
        for index in range(10):
            p = sources(c, index)
            for kind, values in [
                ('needs_info', dict(request=p['rid'], card=p['cid'])),
                ('note_corrected', dict(st='daily_note', subject=p['note'])),
                ('class_meetup_cancelled', dict(key=f"event:{p['event']}:{uid}")),
                ('org_post', dict(st='feed_post', subject=p['post'])),
                ('new_card', dict(card=p['batch'])),
            ]:
                add_notice(c, user, kind, **values)
    counts = []
    for size in (20, 50):
        with queries(seeded_db) as sql:
            result = notifications.listing(user, 1, size, '-created_at')
        counts.append(len(sql))
        with queries(seeded_db) as old_sql:
            expected = legacy_listing(user, 1, size, '-created_at')
        assert result == expected
        print(f'[TEST] mixed role={user.role} size={size} SQL before={len(old_sql)} after={len(sql)}')
        assert len(sql) <= 12
        for table in targets.TABLES:
            assert sum(s.startswith(f'SELECT * FROM {table} WHERE') for s in sql) <= 1
    assert counts[0] == counts[1]
    # 각 이동 종류의 읽음 응답도 전체 필드를 대조해요.
    from notification_targets_reference import enrich as legacy_enrich
    for n in result['items'][:5]:
        with queries(seeded_db) as sql:
            read = notifications.read(user, n['id'])
        with transaction() as c:
            raw = dict(c.execute(text('SELECT * FROM notifications WHERE id=:id'), dict(id=n['id'])).mappings().one())
            expected = legacy_enrich(c, user, [raw])[0]
        assert read == expected
        assert len(sql) <= 12


@pytest.mark.parametrize('uid', [seed.PARENT, seed.TEACHER, seed.DIRECTOR])
def test_all_kinds_and_current_permissions_match_original(seeded_db, uid):
    from copy import deepcopy
    from typing import get_args
    from app.api.schemas.views import NotificationView
    from app.core import scope
    from notification_targets_reference import enrich as legacy_enrich

    user = users.get_user(uid)
    kinds = get_args(NotificationView.model_fields['kind'].annotation)
    rows = []
    with transaction() as c:
        p = sources(c)
        request_ids = [p['rid']]
        for request_type in ('consultation', 'complaint', 'medication', 'pickup'):
            rid = uuid4()
            c.execute(text("""INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,client_request_id,type,body)
                VALUES (:rid,:org,:room,:child,:parent,:key,:type,'[TEST] 요청')"""),
                p | dict(rid=rid, key=str(rid), type=request_type))
            request_ids.append(rid)
        # 현재 반 밖 요청도 배정 카드가 있으면 선생님은 열 수 있어요.
        c.execute(text('UPDATE requests SET classroom_id=:room WHERE id=:id'), dict(room=seed.CLASS_SUN, id=p['rid']))
        c.execute(text('UPDATE daily_note_inputs SET classroom_id=:room WHERE id=:id'), dict(room=seed.CLASS_SUN, id=p['input']))
        for kind in kinds:
            base = dict(kind=kind, request_id=None, card_id=None, subject_type=None, subject_id=None, dedupe_key='')
            if kind.startswith('note_'):
                variants = [base | dict(subject_type='daily_note', subject_id=p['note'])]
            elif kind.startswith('class_meetup_'):
                eid = c.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
                    VALUES (:org,'system',:kind,jsonb_build_object('meetup_id',CAST(:meetup AS text))) RETURNING id"""), p | dict(kind=kind))
                variants = [base | dict(dedupe_key=f'event:{eid}:{uid}'),
                            base | dict(subject_type='class_meetup', subject_id=p['meetup'])]
            elif kind == 'org_post':
                variants = [base | dict(subject_type='feed_post', subject_id=p['post'])]
            elif kind == 'memory_candidate':
                variants = [base | dict(card_id=p['batch']), base | dict(subject_type='card', subject_id=p['batch'])]
            elif kind in ('join_requested', 'feed_comment', 'bus_arriving', 'photo_face_candidate',
                          'class_photo_published', 'class_photo_failed', 'join_approved'):
                variants = [base]
            else:
                variants = [base | dict(request_id=rid, card_id=p['cid']) for rid in request_ids]
            for n in variants:
                rows.append(n)
                # DB에서 지원하는 참조는 실제 목록으로, 나머지 호환 분기는 enrich로 대조해요.
                if n['subject_type'] not in ('card', 'class_meetup'):
                    add_notice(c, user, kind, request=n['request_id'], card=n['card_id'],
                               st=n['subject_type'], subject=n['subject_id'], **({'key': n['dedupe_key']} if n['dedupe_key'] else {}))
        for requester, child in [(seed.PARENT, None), (seed.PARENT_OTHER, seed.CHILD)]:
            rid = uuid4()
            c.execute(text('''INSERT INTO requests(id,org_id,requester_id,client_request_id,type,body,child_id)
                VALUES (:id,:org,:requester,:key,'inquiry','[TEST] 권한',:child)'''),
                dict(id=rid, org=seed.ORG, requester=requester, key=str(rid), child=child))
            rows.append(dict(kind='new_card', request_id=rid))
        post = uuid4()
        c.execute(text('''INSERT INTO feed_posts(id,org_id,lane,classroom_id,author_id,body)
            VALUES (:id,:org,'class',:room,:teacher,'[TEST] 반 글')'''), p | dict(id=post))
        rows.append(dict(kind='org_post', subject_type='feed_post', subject_id=post))
        # 참조가 사라졌거나 다른 원에 있거나 옛 이력 키가 망가진 경우도 그대로예요.
        for table, kind, st in [('daily_notes', 'note_corrected', 'daily_note'),
                                ('class_meetups', 'class_meetup_cancelled', 'class_meetup'),
                                ('feed_posts', 'org_post', 'feed_post'), ('cards', 'new_card', 'card')]:
            rows.append(dict(kind=kind, subject_type=st, subject_id=uuid4(), dedupe_key=''))
        for detail, action in [({'meetup_id': 'broken'}, 'class_meetup_cancelled'), ({}, 'class_meetup_cancelled'),
                               ({'meetup_id': str(p['meetup'])}, 'class_meetup_fixed')]:
            import json
            eid = c.scalar(text("""INSERT INTO events(org_id,actor_type,action,detail)
                VALUES (:org,'system',:action,CAST(:detail AS jsonb)) RETURNING id"""),
                p | dict(action=action, detail=json.dumps(detail)))
            rows.append(dict(kind='class_meetup_cancelled', dedupe_key=f'event:{eid}:{uid}'))
        rows.extend([dict(kind='class_meetup_cancelled', dedupe_key=f"event:{p['event']}:{seed.PARENT_OTHER}"),
                     dict(kind='new_card', request_id=uuid4()),
                     dict(kind='new_card', subject_type='card', subject_id=p['cid'])])
        foreign = uuid4()
        c.execute(text("""INSERT INTO feed_posts(id,org_id,lane,author_id,body)
            VALUES (:id,:org,'org',:author,'[TEST] 다른 원')"""),
            dict(id=foreign, org=seed.NEIGHBORHOOD_ORG, author=seed.NEIGHBORHOOD_PARENT))
        rows.append(dict(kind='org_post', subject_type='feed_post', subject_id=foreign))

    mutations = [None,
        ('UPDATE classroom_staff SET valid_to=CURRENT_DATE-1 WHERE user_id=:teacher', p),
        ('UPDATE cards SET assignee_id=:other WHERE id=:cid', p | dict(other=seed.TEACHER_OTHER)),
        ('UPDATE classroom_staff SET valid_from=CURRENT_DATE+1,valid_to=NULL WHERE user_id=:teacher', p),
        ('UPDATE classroom_staff SET valid_from=CURRENT_DATE,valid_to=CURRENT_DATE WHERE user_id=:teacher', p),
        ('DELETE FROM child_guardians WHERE user_id=:parent AND child_id=:child', p),
        ("UPDATE daily_notes SET status='draft' WHERE id=:note", p),
        ("UPDATE feed_posts SET status='hidden' WHERE id=:post", p),
        ("UPDATE feed_posts SET status='published',deleted_at=now() WHERE id=:post", p),
        ('DELETE FROM class_meetups WHERE id=:meetup', p),
        ('DELETE FROM daily_notes WHERE id=:note', p),
    ]
    for mutation in mutations:
        if mutation:
            with transaction() as c:
                c.execute(text(mutation[0]), mutation[1])
        with transaction() as c:
            batch = targets.Batch(c, user, rows)
            # 기존 권한 함수와도 직접 대조해요.
            assert [b for b in batch.data['children'].values() if scope.child_visible(c, user, b)] == batch.children
            for req in batch.data['requests'].values():
                assert batch.request_visible(req) == scope.request_visible(c, user, req)
            assert targets.enrich(c, user, deepcopy(rows)) == legacy_enrich(c, user, deepcopy(rows))
        assert notifications.listing(user, 1, 500, '-created_at') == legacy_listing(user, 1, 500, '-created_at')
    print(f'[TEST] role={user.role} all {len(kinds)} kinds, {len(mutations)} permission/deletion states identical')
