"""같은 원의 대상과 현재 권한만 읽어요. 알림 행이나 DB 구조는 바꾸지 않아요."""
from functools import cache

from sqlalchemy import text

from app.core import notification_targets, scope


TABLES = {'requests', 'cards', 'daily_notes', 'events', 'class_meetups', 'feed_posts', 'children', 'daily_note_inputs'}


def enrich(connection, user, rows):
    children = [dict(c) for c in connection.execute(text('SELECT * FROM children WHERE org_id=:org ORDER BY id'),
                {'org': user.org_id}).mappings() if scope.child_visible(connection, user, c)]

    @cache
    def lookup(table, key):
        if not key or table not in TABLES:
            return None
        where = "'event:'||id||':'||CAST(:user AS text)=:key" if table == 'events' else 'id=:key'
        row = connection.execute(text(f'SELECT * FROM {table} WHERE org_id=:org AND {where}'),
                                 {'org': user.org_id, 'key': key, 'user': user.id}).mappings().one_or_none()
        if row is None:
            return None
        row = dict(row)
        if table == 'requests' and not scope.request_visible(connection, user, row):
            return None
        if table == 'daily_notes':
            child = lookup('children', row['child_id'])
            if not child or (user.role == 'parent' and row['status'] != 'sent'):
                return None
        if table == 'children' and not scope.child_visible(connection, user, row):
            return None
        if table == 'cards':
            source = lookup('requests', row['request_id']) if row['request_id'] else lookup('daily_note_inputs', row['subject_id'])
            if user.role != 'director' and row['assignee_id'] != user.id and not (source and scope._classroom(connection, user, source['classroom_id'])):
                return None
        if table == 'feed_posts' and (row['lane'] != 'org' or row['deleted_at'] or row['status'] != 'published'):
            return None
        return row

    for row in rows:
        row['target'] = notification_targets.resolve(user, row, lookup, children)
    return rows
