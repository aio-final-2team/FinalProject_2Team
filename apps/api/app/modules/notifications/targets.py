"""같은 원의 대상과 현재 권한을 목록 단위로 읽어요. 캐시는 이번 응답 안에서만 써요."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import text

from app.core import notification_targets
from app.core.schedule import KST


TABLES = {'requests', 'cards', 'daily_notes', 'events', 'class_meetups', 'feed_posts', 'children', 'daily_note_inputs'}


class Batch:
    def __init__(self, connection, user, rows):
        self.user, self.data = user, {table: {} for table in TABLES}

        def load(table, keys):
            keys = list({key for key in keys if key})
            if keys:
                where = "'event:'||id||':'||CAST(:user AS text)=ANY(CAST(:keys AS text[]))" if table == 'events' else 'id=ANY(CAST(:keys AS uuid[]))'
                found = connection.execute(text(f'SELECT * FROM {table} WHERE org_id=:org AND {where}'),
                    dict(org=user.org_id, user=user.id, keys=keys)).mappings()
                self.data[table] = {f"event:{r['id']}:{user.id}" if table == 'events' else r['id']: dict(r) for r in found}

        load('cards', [r.get('card_id') for r in rows] + [r.get('subject_id') for r in rows if r.get('subject_type') == 'card'])
        cards = list(self.data['cards'].values())
        load('requests', [r.get('request_id') for r in rows] + [c['request_id'] for c in cards])
        load('daily_note_inputs', [c['subject_id'] for c in cards if not c['request_id']])
        load('daily_notes', [r.get('subject_id') for r in rows
                             if r.get('subject_type') == 'daily_note' or r['kind'].startswith('note_')])
        load('feed_posts', [r.get('subject_id') for r in rows if r['kind'] == 'org_post'])
        load('events', [r.get('dedupe_key') for r in rows if r['kind'].startswith('class_meetup_')])
        meetups = [r.get('subject_id') for r in rows if r.get('subject_type') == 'class_meetup']
        for event in self.data['events'].values():
            try:
                meetups.append(UUID(event['detail']['meetup_id']))
            except (ValueError, KeyError, TypeError):
                pass
        load('class_meetups', meetups)
        self.data['children'] = {r['id']: dict(r) for r in connection.execute(text(
            'SELECT * FROM children WHERE org_id=:org ORDER BY id'), dict(org=user.org_id)).mappings()}
        params = dict(org=user.org_id, user=user.id, today=datetime.now(KST).date(), ids=list(self.data['requests']))
        self.guardians = set(connection.scalars(text(
            'SELECT child_id FROM child_guardians WHERE org_id=:org AND user_id=:user'), params)
            ) if user.role == 'parent' else set()
        self.rooms = set(connection.scalars(text('''SELECT classroom_id FROM classroom_staff WHERE org_id=:org AND user_id=:user
            AND (valid_from IS NULL OR valid_from<=:today) AND (valid_to IS NULL OR valid_to>=:today)'''), params)) if user.role == 'teacher' else set()
        self.assigned = set(connection.scalars(text('''SELECT request_id FROM cards WHERE org_id=:org AND assignee_id=:user
            AND request_id=ANY(CAST(:ids AS uuid[]))'''), params)) if user.role == 'teacher' else set()
        self.children = [c for c in self.data['children'].values() if self.child_visible(c)]

    def classroom(self, classroom_id):
        return self.user.role == 'director' or (self.user.role == 'teacher' and classroom_id in self.rooms)

    def child_visible(self, row):
        return row['id'] in self.guardians if self.user.role == 'parent' else self.classroom(row['classroom_id'])

    def request_visible(self, row):
        if self.user.role == 'parent':
            return row['requester_id'] == self.user.id and (row['child_id'] is None or row['child_id'] in self.guardians)
        return self.classroom(row['classroom_id']) or (self.user.role == 'teacher' and row['id'] in self.assigned)

    def lookup(self, table, key):
        row = self.data.get(table, {}).get(key)
        if row is None:
            return None
        if table == 'requests' and not self.request_visible(row):
            return None
        if table == 'daily_notes':
            child = self.lookup('children', row['child_id'])
            if not child or (self.user.role == 'parent' and row['status'] != 'sent'):
                return None
        if table == 'children' and not self.child_visible(row):
            return None
        if table == 'cards':
            source = self.lookup('requests', row['request_id']) if row['request_id'] else self.lookup('daily_note_inputs', row['subject_id'])
            if self.user.role != 'director' and row['assignee_id'] != self.user.id and not (source and self.classroom(source['classroom_id'])):
                return None
        if table == 'feed_posts' and (row['lane'] != 'org' or row['deleted_at'] or row['status'] != 'published'):
            return None
        return row


def enrich(connection, user, rows, *, batch=None):
    batch = batch or Batch(connection, user, rows)
    for row in rows:
        row['target'] = notification_targets.resolve(user, row, batch.lookup, batch.children)
    return rows
