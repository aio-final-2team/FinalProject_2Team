"""AI가 자료에서 옮긴 일정을 원문 줄과 같이 보여 준다. 확인하고 고치는 것은 원 일정의 확인(calendar.confirm)이 한다."""

from datetime import timedelta

from sqlalchemy import text

from app.core.calendar import disputed
from app.core import page_images
from app.core.db import transaction
from app.core.schedule import school_day
from app.modules.documents import calendar, compare_jobs, compare_review


def _groups(rows):
    """매주 하는 일의 확인 전 줄은 원문이 한 줄이라 한 줄로 보인다."""
    groups = {}
    for row in rows:
        groups.setdefault((row["status"], row["evidence"].get("series") or row["id"]), []).append(row)
    return groups.values()


def _lines(rows, checks, matched):
    """확인 화면의 줄들. 지난 일은 이제 와서 물을 것이 없어 뺀다. matched는 앞 판과 견주기까지 끝났는지다."""
    today, waiting = compare_jobs.today(), disputed(rows, checks)
    rows = [row for row in rows if (row["end_date"] or row["date"]) >= today]
    carried = {row["occasion"]: row for row in rows if row["status"] == "confirmed" and row["evidence"].get("carried")}
    moved = {row["occasion"] for row in rows if row["status"] == "pending" and row["occasion"] in carried}
    lines = []
    for group in _groups(rows):
        row, at = group[0], group[0]["evidence"]
        old = carried.get(row["occasion"])
        if row is old and (row["occasion"] in moved or not matched):
            continue
        lines.append(dict(
            {key: row[key] for key in ("id", "status", "title", "date", "end_date", "closed", "kind", "location")},
            quote=at.get("quote", ""), reason=at.get("reason"), weekdays=at.get("weekdays", []) if len(group) > 1 else [],
            last_date=group[-1]["date"] if len(group) > 1 else None, conflict=row["id"] in waiting, missing=row is old,
            before=old and row is not old and row["status"] == "pending" and dict(
                event_id=old["id"], date=old["date"], end_date=old["end_date"], closed=old["closed"]) or None))
    return lines


STATES = {"open": "reading", "failed": "failed"}


def view(user, doc):
    if user.role == "parent" or doc["ingest_status"] != "succeeded" or doc["status"] != "active":
        return None
    with transaction() as conn:
        rows = calendar.events_of(conn, user.org_id, doc["id"])
        job = conn.scalar(text("SELECT status FROM agent_dispatch WHERE org_id=:org AND source_kind='event_read' AND source_id=:doc"),
                          dict(org=user.org_id, doc=str(doc["id"])))
        if not rows and job is None:
            return None
        lines = _lines(rows, compare_review.unsettled(conn, user.org_id),
                       compare_jobs.state(conn, user.org_id, doc["id"]) == "done")
    return dict(state=STATES.get(job) or ("ready" if lines else "empty"), rows=lines, unread_pages=page_images.missing(doc["id"]),
                partial_pages=page_images.missing(doc["id"], kind="partial"))


def tasks(conn, org):
    """원장이 할 일. 확인 전 쉬는 날은 날마다 한 번, 날짜를 확인할 줄은 자료마다 한 번 묻는다. 담임이 있는 반 자료는 담임 몫이다."""
    from app.modules.requests.commands import homeroom_teacher

    checks, found = compare_review.unsettled(conn, org), {}
    for row in calendar.events(conn, org, ("pending", "unread", "confirmed")):
        found.setdefault(row["document_id"], []).append(row)
    shut = calendar.closed_spans(conn, org)
    closed, unclear = {}, []
    for doc, rows in found.items():
        lines = _lines(rows, checks, compare_jobs.state(conn, org, doc) == "done")
        about = dict(id=doc, title=rows[0]["document_title"])
        for line in lines:
            span = line["date"], line["end_date"]
            if (line["closed"] and line["status"] == "pending" and not line["conflict"] and not line["before"]
                    and any(school_day(span[0] + timedelta(days=n))
                            for n in range(((span[1] or span[0]) - span[0]).days + 1))
                    and not any(first <= span[0] and (span[1] or span[0]) <= (last or first) for first, last in shut)):
                closed.setdefault(span, dict(about, kind="closed", what=line["title"], date=span[0], end_date=span[1]))
        if any(line["status"] == "unread" or line["missing"] or line["before"] and not line["conflict"] for line in lines) and not any(
                homeroom_teacher(conn, dict(org_id=org, classroom_id=room)) for room in rows[0]["classroom_ids"]):
            unclear.append(dict(about, kind="events", what=None))
    return [closed[span] for span in sorted(closed, key=lambda span: (span[0], span[1] or span[0]))] + unclear
