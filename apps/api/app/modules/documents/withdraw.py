"""같은 원의 일정 잠금 안에서 자료를 내리고 남는 자료에 확인 기록을 잇는다."""
import json

from sqlalchemy import text

from app.core import document_withdraw as rules
from app.core.db import transaction
from app.core.request_id import active_trace_id
from app.modules.documents import calendar
from app.modules.documents.ingest import _row, in_scope


def materials(conn, org, doc):
    args = dict(org=org, doc=doc)
    events = [dict(e) for e in conn.execute(text("""
        SELECT e.*,d.visibility,
            ARRAY(SELECT classroom_id FROM document_classrooms WHERE org_id=d.org_id AND document_id=d.id) AS classroom_ids
        FROM org_events e JOIN documents d ON (d.id,d.org_id)=(e.document_id,e.org_id)
        WHERE e.org_id=:org AND (d.status='active' OR d.id=:doc) AND e.status<>'replaced' ORDER BY e.id
    """), args).mappings()]
    menus = [dict(m) for m in conn.execute(text("""
        SELECT b.document_id,b.day,b.meal,d.visibility,
            ARRAY(SELECT classroom_id FROM document_classrooms WHERE org_id=d.org_id AND document_id=d.id) AS classroom_ids
        FROM menu_book b JOIN documents d ON (d.id,d.org_id)=(b.document_id,b.org_id)
        WHERE b.org_id=:org AND d.status='active' AND d.ingest_status='succeeded'
          AND b.status NOT IN ('empty','replaced') AND b.day IS NOT NULL
          AND coalesce(d.effective_from,b.day)<=b.day AND coalesce(d.effective_to,b.day)>=b.day
    """), args).mappings()]
    return events, menus, list(conn.scalars(text("SELECT id FROM classrooms WHERE org_id=:org"), args))


def info(user, document):
    if user.role == "parent":
        return None
    with transaction() as conn:
        row = _row(conn, user.org_id, document["id"])
        return rules.plan(user, row, *materials(conn, user.org_id, row["id"]))[0]


def withdraw(user, document_id):
    in_scope(user, document_id)
    with transaction() as conn:
        calendar.lock(conn, user.org_id)
        row = _row(conn, user.org_id, document_id)
        events, menus, classrooms = materials(conn, user.org_id, document_id)
        rules.permission(user, row, events)
        if row["status"] == "superseded":
            return
        counts, transfers = rules.plan(user, row, events, menus, classrooms)
        for source, target in transfers:
            conn.execute(text("""
                UPDATE org_events SET status='confirmed',confirmed_by=:who,confirmed_at=:at WHERE id=:id AND org_id=:org
            """), dict(org=user.org_id, id=target["id"], who=source["confirmed_by"], at=source["confirmed_at"]))
        digest = conn.scalar(text("SELECT content_sha256 FROM documents WHERE org_id=:org AND id=:id"),
                             dict(org=user.org_id, id=document_id))
        conn.execute(text("UPDATE documents SET status='superseded',content_sha256=:sha WHERE org_id=:org AND id=:id"),
                     dict(org=user.org_id, id=document_id, sha=rules.released(document_id, digest)))
        # checked는 자료를 사람이 확인한 이력에도 쓰는 기존 종류다. 내리기는 operation으로 구분한다.
        conn.execute(text("""
            INSERT INTO events(org_id,actor_type,actor_id,action,detail) VALUES (:org,'user',:who,'checked',CAST(:detail AS jsonb))
        """), dict(org=user.org_id, who=user.id, detail=json.dumps(dict(
            operation="document_withdrawn", document_id=str(document_id), trace_id=active_trace_id.get(), **counts))))
        conn.execute(text("""
            DELETE FROM notifications WHERE org_id=:org AND status='pending'
              AND split_part(dedupe_key,':',1) IN ('event_read','menu_read','doc_compare')
              AND split_part(dedupe_key,':',2)=:doc
        """), dict(org=user.org_id, doc=str(document_id)))
        calendar.sync_reminders(conn, user.org_id)
