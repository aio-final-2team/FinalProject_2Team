"""실제 DB와 같은 권한·정렬·삭제·명시 메모 우선 규칙이에요."""

from datetime import date
from uuid import uuid4

from app.mock import store


def list_records(user, classroom_id, note_date, *, days=1, child_id=None):
    start = date.fromordinal(max(1, note_date.toordinal() - days + 1))
    with store._lock:
        store.classroom_in_scope(user, classroom_id)
        active = [r for r in store.state().daily_records.values()
                  if (r["org_id"], r["classroom_id"]) == (user.org_id, classroom_id)
                  and r["deleted_at"] is None
                  and (child_id is None or r["child_id"] == child_id)]
        items = [dict(r) for r in sorted(
            (r for r in active if start <= r["note_date"] <= note_date),
            key=lambda r: (-r["note_date"].toordinal(), r["child_id"], r["created_at"], r["id"]),
        )]
        previous_date = (max((r["note_date"] for r in active if r["note_date"] < start), default=None)
                         if (days > 1 or child_id is not None) else None)
        return {"items": items, "previous_date": previous_date}


def _rows(org_id, classroom_id, note_date):
    return sorted((r for r in store.state().daily_records.values()
                   if (r["org_id"], r["classroom_id"], r["note_date"]) == (org_id, classroom_id, note_date)
                   and r["deleted_at"] is None), key=lambda r: (r["child_id"], r["created_at"], r["id"]))


def create(user, classroom_id, body):
    with store._lock:
        children = store.classroom_children(user, classroom_id)
        if body.child_id not in {c.id for c in children}:
            store.deny(user)
        if getattr(body, "once", False):
            for r in _rows(user.org_id, classroom_id, body.note_date):
                if (r["child_id"], r["author_id"], r["body"]) == (body.child_id, user.id, body.body):
                    return dict(r)
        row = {**body.model_dump(exclude={"once"}), "id": uuid4(), "org_id": user.org_id, "classroom_id": classroom_id,
               "author_id": user.id, "created_at": store.now(), "deleted_at": None}
        store.state().daily_records[row["id"]] = row
        return dict(row)


def delete(user, record_id):
    with store._lock:
        row = store.state().daily_records.get(record_id)
        if row is None or row["org_id"] != user.org_id or row["deleted_at"] is not None:
            store.deny(user)
        if row["author_id"] != user.id:
            store.classroom_in_scope(user, row["classroom_id"])
        row.update(deleted_at=store.now(), body="")


def with_record_memos(entry, memos):
    grouped = {}
    for row in _rows(entry.org_id, entry.classroom_id, entry.note_date):
        grouped.setdefault(row["child_id"], []).append(row["body"])
    return {**{child: "\n".join(lines) for child, lines in grouped.items()}, **memos}
