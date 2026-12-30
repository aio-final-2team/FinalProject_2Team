"""기관·반 범위를 확인하고 기록을 저장하며 삭제 표시는 보존해요."""

from datetime import date

from sqlalchemy import text

from app.core import scope
from app.core.db import transaction


def list_records(user, classroom_id, note_date, *, days=1, child_id=None):
    start = date.fromordinal(max(1, note_date.toordinal() - days + 1))
    values = {"org": user.org_id, "class": classroom_id, "start": start, "date": note_date}
    child_sql = ""
    if child_id is not None:
        child_sql = " AND child_id=:child"
        values["child"] = child_id
    with transaction() as connection:
        scope.classroom_in_scope(user, classroom_id, connection=connection)
        items = [dict(row) for row in connection.execute(text(f"""
            SELECT * FROM daily_records WHERE org_id=:org AND classroom_id=:class
              AND note_date BETWEEN :start AND :date AND deleted_at IS NULL{child_sql}
            ORDER BY note_date DESC,child_id,created_at,id
        """), values).mappings()]
        previous_date = (connection.scalar(text(f"""
            SELECT max(note_date) FROM daily_records WHERE org_id=:org AND classroom_id=:class
              AND note_date<:start AND deleted_at IS NULL{child_sql}
        """), values) if (days > 1 or child_id is not None) else None)
        return {"items": items, "previous_date": previous_date}


def create(user, classroom_id, body):
    with transaction() as connection:
        scope.classroom_in_scope(user, classroom_id, connection=connection)
        child = scope.child_in_scope(user, body.child_id, connection=connection)
        scope._checked(user, child, child["classroom_id"] == classroom_id, "child", body.child_id)
        values = {**body.model_dump(), "org": user.org_id, "class": classroom_id, "author": user.id}
        if getattr(body, "once", False):
            # 같은 카드를 동시에 두 번 눌러도 한 줄만 남게 선생님마다 차례로 봐요.
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": f"daily_record:{user.id}"})
            if same := connection.execute(text("""
                SELECT * FROM daily_records WHERE org_id=:org AND classroom_id=:class AND child_id=:child_id
                  AND note_date=:note_date AND author_id=:author AND body=:body AND deleted_at IS NULL
                ORDER BY created_at,id LIMIT 1
            """), values).mappings().one_or_none():
                return dict(same)
        return dict(connection.execute(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:class,:child_id,:note_date,:body,:author) RETURNING *
        """), values).mappings().one())


def delete(user, record_id):
    with transaction() as connection:
        row = connection.execute(text("""
            SELECT * FROM daily_records WHERE id=:id AND org_id=:org AND deleted_at IS NULL FOR UPDATE
        """), {"id": record_id, "org": user.org_id}).mappings().one_or_none()
        scope._checked(user, row, row is not None, "daily_record", record_id)
        if row["author_id"] != user.id:
            scope.classroom_in_scope(user, row["classroom_id"], connection=connection)
        erase(connection, user.org_id, record_id)


def erase(connection, org_id, record_id, deleted_at=None):
    """삭제 시 원문도 지운다. 복원 뒤 재적용할 때는 최초 삭제 시각을 보존한다."""
    return connection.execute(text("""
        UPDATE daily_records SET deleted_at=coalesce(:at,now()),body=''
        WHERE id=:id AND org_id=:org AND deleted_at IS NULL
    """), {"id": record_id, "org": org_id, "at": deleted_at}).rowcount


def with_record_memos(connection, entry, memos):
    rows = connection.execute(text("""
        SELECT child_id::text, string_agg(body,E'\n' ORDER BY created_at,id) FROM daily_records
        WHERE org_id=:org AND classroom_id=:class AND note_date=:date AND deleted_at IS NULL
        GROUP BY child_id
    """), {"org": entry["org_id"], "class": entry["classroom_id"], "date": entry["note_date"]})
    return {**dict(rows.all()), **memos}
