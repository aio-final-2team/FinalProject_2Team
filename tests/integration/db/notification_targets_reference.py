"""[TEST] #925의 변경 전 구현. 묶음 조회와 전체 응답을 대조하는 기준이에요."""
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

from app.modules.notifications.notifications import CHILD_ID, CALENDAR_ACCESS, REQUEST_ACCESS, _failed_photo_dates


def listing(user, page, size, sort):
    from app.core.db import transaction
    from app.core import scope
    from app.modules.requests.ports import get_requests
    with transaction() as connection:
        # 발송·재시도 상태와 별개로 노출은 기존 계약의 deliver_after를 기준으로 해요.
        rows = [dict(row) for row in connection.execute(text(f'''
            SELECT n.*,{CHILD_ID} AS child_id FROM notifications n
            WHERE n.org_id=:org AND n.recipient_id=:user AND n.deliver_after<=now()
              AND {CALENDAR_ACCESS} AND {REQUEST_ACCESS}
            ORDER BY n.created_at,n.id
        '''), {'org': user.org_id, 'user': user.id}).mappings()]
        if sort.startswith('-'):
            rows.reverse()
        items = rows[(page-1)*size:page*size]
        # 담임 기간이 끝났거나 카드를 넘긴 선생님에게 옛 알림으로 보호자 글·아이 이름이 보이지 않게, 지금 볼 수 있는 것만 채워요.
        found = get_requests(connection, user.org_id, {row['request_id'] for row in items if row['request_id']})
        seen = {key: req for key, req in found.items() if scope.request_visible(connection, user, req)}
        children = {c['id']: c for c in connection.execute(text(
            "SELECT id,classroom_id,display_name FROM children WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))"),
            {'org': user.org_id, 'ids': [row['child_id'] for row in items if row['child_id']]}).mappings()}
        known = {key for key, child in children.items() if scope.child_visible(connection, user, child)}
        photo_dates = _failed_photo_dates(connection, user, items)
        for row in items:
            req, child = seen.get(row['request_id'], {}), row.pop('child_id')
            # 요청에 매인 알림은 그 요청을, 알림장·사진 알림은 그 아이를 볼 수 있어야 이름이 보여요.
            shown = child in children and (bool(req) if row['request_id'] else child in known)
            row.update(request_type=req.get('type'), request_title=req.get('title'),
                       child_name=children[child]['display_name'] if shown else None,
                       photo_date=photo_dates.get(row['dedupe_key']))
        return {'items': enrich(connection, user, items), 'total': len(rows), 'page': page, 'size': size}
