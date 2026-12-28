"""같은 기관의 일정 조회·확인한 일정 쓰기와 자료 활성화 시 교사 알림 갱신."""

from datetime import datetime

from sqlalchemy import text

from app.core import scope
from app.core.calendar import carried, check_closed_day, confirmed_item, items, reminders
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.notifications import settings


def sync_reminders(connection, org, documents):
    now = datetime.now(KST)
    teachers = connection.execute(text("""
        SELECT u.id, coalesce(json_agg(json_build_object('id',s.classroom_id))
            FILTER (WHERE s.classroom_id IS NOT NULL),'[]') AS classrooms
        FROM users u LEFT JOIN classroom_staff s ON (s.user_id,s.org_id)=(u.id,u.org_id)
          AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
        WHERE u.org_id=:org AND u.is_active AND u.role='teacher' GROUP BY u.id
    """), dict(org=org, today=now.date())).mappings()
    plan = reminders(documents, teachers, now, connection=connection, lookup=settings.get)
    # held도 목록에는 보인다. 사라진 예약만 지우고 발송 이력과 그대로인 행의 ID·재시도는 보존한다.
    connection.execute(text("""
        DELETE FROM notifications WHERE org_id=:org AND status='pending' AND dedupe_key LIKE 'calendar:%'
          AND NOT (dedupe_key=ANY(:keys))
    """), dict(org=org, keys=list(plan)))
    if plan:
        connection.execute(text("""
            INSERT INTO notifications(org_id,recipient_id,kind,title,body,dedupe_key,deliver_after,next_attempt_at)
            VALUES (:org,:recipient_id,:kind,:title,:body,:dedupe_key,:deliver_after,:deliver_after)
            ON CONFLICT (dedupe_key) DO NOTHING
        """), [dict(row, org=org) for row in plan.values()])


EVENTS = """SELECT e.id,e.org_id,e.title,e.date,e.end_date,e.closed,e.document_id,d.title AS document_title,
    d.doc_type,d.effective_from,d.visibility,
    ARRAY(SELECT dc.classroom_id FROM document_classrooms dc WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id)) AS classroom_ids
    FROM org_events e JOIN documents d ON (d.id,d.org_id)=(e.document_id,e.org_id) WHERE e.org_id=:org"""


def events(connection, org):
    """사용 중인 자료의 확인한 일정만이에요. 새 판으로 바뀐 옛 자료의 일정은 carry_events가 옮긴 것만 남아요."""
    return [dict(r) for r in connection.execute(text(EVENTS + " AND d.status='active' ORDER BY e.date,e.id"), {"org": org}).mappings()]


def closed_spans(connection, org):
    """원 쉬는 날 판단(schedule.school_day)에 넘길 확인된 휴원·방학 기간이에요."""
    return [(e["date"], e["end_date"]) for e in events(connection, org) if e["closed"]]


def carry_events(connection, org, old, parsed):
    rows = connection.execute(text(EVENTS + " AND e.document_id=:old"), {"org": org, "old": old}).mappings().all()
    connection.execute(text("UPDATE org_events SET document_id=:new WHERE org_id=:org AND id=ANY(:ids)"),
                       {"org": org, "new": parsed.meta.id, "ids": [e["id"] for e in carried(rows, parsed)]})


def listing(user, start, end):
    with transaction() as connection:
        rows = connection.execute(text("""
            SELECT d.*, ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
                             WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id)) AS classroom_ids,
                   coalesce((SELECT jsonb_agg(jsonb_build_object('chunk_index',ch.chunk_index,
                       'location',ch.location,'content',ch.content) ORDER BY ch.chunk_index)
                       FROM document_chunks ch WHERE (ch.document_id,ch.org_id)=(d.id,d.org_id)), '[]') AS chunks
            FROM documents d WHERE d.org_id=:org AND d.status='active' AND d.ingest_status='succeeded'
              AND d.doc_type IN ('schedule','notice') AND :staff ORDER BY d.id
        """), {"org": user.org_id, "staff": user.role != "parent"}).mappings().all()
        return items(user, rows, start, end, events(connection, user.org_id))


def confirm(user, body):
    """선생님·원장이 자료를 보고 일정을 확인해요. 같은 자료·날짜·이름이면 끝날·쉬는 날만 고쳐요."""
    from app.modules.documents.ingest import in_scope

    document = in_scope(user, body["document_id"])
    if document["status"] != "active":
        raise ApiError(422, "VALIDATION_FAILED", "사용 중인 자료로만 확인할 수 있어요.", field="document_id")
    if document["classroom_ids"] and body["closed"]:
        # 쉬는 날은 원 전체가 쉬는 날이라 원 전체 자료로만 정해요. 반 자료로 정하면 다른 반 상담 후보·등원일까지 빠져요.
        raise ApiError(422, "VALIDATION_FAILED", "쉬는 날은 원 전체 자료로만 정할 수 있어요.", field="closed")
    with transaction() as connection:
        was_closed = connection.scalar(text("""
            SELECT closed FROM org_events WHERE org_id=:org AND document_id=:document_id AND date=:date AND title=:title
            FOR UPDATE
        """), body | {"org": user.org_id})
        check_closed_day(user, body["closed"], bool(was_closed))
        event_id = connection.scalar(text("""
            INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,confirmed_by)
            VALUES (:org,:document_id,:title,:date,:end_date,:closed,:user)
            ON CONFLICT (org_id,document_id,date,title) DO UPDATE
              SET end_date=EXCLUDED.end_date, closed=EXCLUDED.closed, confirmed_by=EXCLUDED.confirmed_by,
                  confirmed_at=now()
            RETURNING id
        """), body | {"org": user.org_id, "user": user.id})
        row = connection.execute(text(EVENTS + " AND e.id=:id"), {"org": user.org_id, "id": event_id}).mappings().one()
        return confirmed_item(dict(row))


def remove(user, event_id):
    from app.modules.documents.ingest import in_scope

    with transaction() as connection:
        event = connection.execute(text("SELECT document_id,closed FROM org_events WHERE id=:id AND org_id=:org"),
                                   {"id": event_id, "org": user.org_id}).mappings().one_or_none()
    if event is None:
        scope._checked(user, None, False, "org_event", event_id)
    in_scope(user, event["document_id"])
    check_closed_day(user, event["closed"])
    with transaction() as connection:
        connection.execute(text("DELETE FROM org_events WHERE id=:id AND org_id=:org"), {"id": event_id, "org": user.org_id})
