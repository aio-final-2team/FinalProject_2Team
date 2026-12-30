"""알림의 원래 대상을 읽을 때 복원해요. lookup은 현재 권한으로 볼 수 있는 같은 원의 행만 줘요."""
from uuid import UUID

from app.core.constants import CARE_REQUEST_TYPES


def resolve(user, n, lookup, children):
    kind = n['kind']
    gone = {'kind': 'unavailable'}
    # 댓글의 이동 계약은 댓글 기능에서 관리해요.
    if kind == 'feed_comment':
        return None
    if kind == 'join_requested':
        return {'kind': 'join_requests'} if user.role in ('teacher', 'director') else gone
    if n.get('request_id'):
        req = lookup('requests', n['request_id'])
        if not req:
            return gone
        if user.role == 'parent':
            return {'kind': 'consultation' if kind == 'consultation_starting' else 'request', 'id': req['id']}
        if req['type'] in CARE_REQUEST_TYPES:
            return {'kind': 'care', 'id': req['id']}
        if req['type'] == 'consultation' and user.role == 'teacher':
            return {'kind': 'consultation', 'id': req['id']}
        card = lookup('cards', n.get('card_id') or (n.get('subject_id') if n.get('subject_type') == 'card' else None))
        return {'kind': 'card', 'id': card['id']} if card else {'kind': 'request', 'id': req['id']}
    if n.get('subject_type') == 'daily_note' or kind.startswith('note_'):
        note = lookup('daily_notes', n.get('subject_id'))
        return dict(kind='daily_note', id=note['id'], child_id=note['child_id'], note_date=note['note_date']) if note else gone
    if kind.startswith('class_meetup_'):
        mid = n.get('subject_id') if n.get('subject_type') == 'class_meetup' else None
        if not mid:
            event = lookup('events', n.get('dedupe_key', ''))
            try:
                mid = UUID(event['detail']['meetup_id']) if event and event['action'] == kind else None
            except (ValueError, KeyError, TypeError):
                mid = None
        meetup = lookup('class_meetups', mid)
        child = next((c for c in children if meetup and c['classroom_id'] == meetup['classroom_id']), None)
        return dict(kind='class_meetup', id=mid, classroom_id=meetup['classroom_id'], child_id=child['id']) if child else gone
    if kind == 'org_post':
        post = lookup('feed_posts', n.get('subject_id'))
        return dict(kind='org_post', id=post['id']) if post else gone
    if n.get('card_id') or n.get('subject_type') == 'card':
        card = lookup('cards', n.get('card_id') or n.get('subject_id'))
        return dict(kind='card', id=card['id']) if card else gone
    return None
