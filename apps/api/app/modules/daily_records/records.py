"""기관·반 범위를 확인하고 기록을 저장하며 삭제 표시는 보존해요."""

from app.core.pii_fields import pii_text

from app.core import scope
from app.core.db import transaction


def list_records(user, classroom_id, note_date):
    with transaction() as connection:
        scope.classroom_in_scope(user, classroom_id, connection=connection)
        return {"items": [dict(row) for row in connection.execute(pii_text("""
            SELECT * FROM daily_records WHERE org_id=:org AND classroom_id=:class AND note_date=:date
              AND deleted_at IS NULL ORDER BY child_id,created_at,id
        """, reads=('daily_records.body',)), {"org": user.org_id, "class": classroom_id, "date": note_date}).mappings()]}


def create(user, classroom_id, body):
    with transaction() as connection:
        scope.classroom_in_scope(user, classroom_id, connection=connection)
        child = scope.child_in_scope(user, body.child_id, connection=connection)
        scope._checked(user, child, child["classroom_id"] == classroom_id, "child", body.child_id)
        return dict(connection.execute(pii_text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:class,:child_id,:note_date,:body,:author) RETURNING *
        """, reads=('daily_records.body',), writes={'body': 'daily_records.body'}), {**body.model_dump(), "org": user.org_id, "class": classroom_id,
               "author": user.id}).mappings().one())


def delete(user, record_id):
    with transaction() as connection:
        row = connection.execute(pii_text("""
            SELECT * FROM daily_records WHERE id=:id AND org_id=:org AND deleted_at IS NULL FOR UPDATE
        """, reads=('daily_records.body',)), {"id": record_id, "org": user.org_id}).mappings().one_or_none()
        scope._checked(user, row, row is not None, "daily_record", record_id)
        if row["author_id"] != user.id:
            scope.classroom_in_scope(user, row["classroom_id"], connection=connection)
        erase(connection, user.org_id, record_id)


def erase(connection, org_id, record_id, deleted_at=None):
    """삭제 시 원문도 지운다. 복원 뒤 재적용할 때는 최초 삭제 시각을 보존한다."""
    return connection.execute(pii_text("""
        UPDATE daily_records SET deleted_at=coalesce(:at,now()),body=:_pii_body
        WHERE id=:id AND org_id=:org AND deleted_at IS NULL
    """, writes={'_pii_body': 'daily_records.body'}, defaults={'_pii_body': ''}), {"id": record_id, "org": org_id, "at": deleted_at}).rowcount


def with_record_memos(connection, entry, memos):
    rows = connection.execute(pii_text("""
        SELECT child_id::text AS child_id,body FROM daily_records
        WHERE org_id=:org AND classroom_id=:class AND note_date=:date AND deleted_at IS NULL
        ORDER BY created_at,id
    """, reads=('daily_records.body',)),
        {"org": entry["org_id"], "class": entry["classroom_id"], "date": entry["note_date"]}).mappings()
    combined = {}
    for row in rows:
        combined.setdefault(row["child_id"], []).append(row["body"])
    return {**{key: "\n".join(value) for key, value in combined.items()}, **memos}
