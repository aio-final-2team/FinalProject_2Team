"""같은 기관의 일정 조회·확인한 일정 쓰기와 자료 활성화 시 교사 알림 갱신."""

from datetime import datetime

from sqlalchemy import text

from app.core import scope
from app.core.calendar import carried, check_closed_day, check_replaced, confirmed_item, event_changed, items, reminders
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.notifications import settings


def lost_days(connection, org):
    """자료끼리 다르게 적힌 날에서 사람이 맞지 않다고 고른 쪽. 달력과 알림은 고른 날만 읽는다."""
    lost = set()
    for choice, facts in connection.execute(text("""
        SELECT choice,facts FROM event_checks WHERE org_id=:org AND classroom_id IS NULL AND choice IN ('new','old')
    """), {"org": org}):
        kept = {day for f in facts if f["side"] == choice for day in f["days"]}
        lost |= {(f["document_id"], f["quote"].strip(), day) for f in facts if f["side"] != choice
                 for day in f["days"] if day not in kept}
    return lost


def sync_reminders(connection, org, documents):
    now = datetime.now(KST)
    teachers = connection.execute(text("""
        SELECT u.id, coalesce(json_agg(json_build_object('id',s.classroom_id))
            FILTER (WHERE s.classroom_id IS NOT NULL),'[]') AS classrooms
        FROM users u LEFT JOIN classroom_staff s ON (s.user_id,s.org_id)=(u.id,u.org_id)
          AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
        WHERE u.org_id=:org AND u.is_active AND u.role='teacher' GROUP BY u.id
    """), dict(org=org, today=now.date())).mappings()
    plan = reminders(documents, teachers, now, connection=connection, lookup=settings.get, lost=lost_days(connection, org))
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
        return items(user, rows, start, end, events(connection, user.org_id), lost_days(connection, user.org_id))


def confirm(user, body):
    """선생님·원장이 자료를 보고 일정을 확인해요. 같은 자료·날짜·이름이면 끝날·쉬는 날만 고쳐요.
    replaces가 있으면 새 일정을 넣고 옛 일정을 지우는 것까지 한 트랜잭션이라, 중간에 멈춰도 두 날짜로 남지 않아요."""
    from app.modules.documents.ingest import in_scope

    document = in_scope(user, body["document_id"])
    if document["status"] != "active":
        raise ApiError(422, "VALIDATION_FAILED", "사용 중인 자료로만 확인할 수 있어요.", field="document_id")
    if document["classroom_ids"] and body["closed"]:
        # 쉬는 날은 원 전체가 쉬는 날이라 원 전체 자료로만 정해요. 반 자료로 정하면 다른 반 상담 후보·등원일까지 빠져요.
        raise ApiError(422, "VALIDATION_FAILED", "쉬는 날은 원 전체 자료로만 정할 수 있어요.", field="closed")
    before, values = body.get("replaces"), {k: v for k, v in body.items() if k != "replaces"} | {"org": user.org_id, "user": user.id}
    with transaction() as connection:
        # 옛 일정을 먼저 잠가요. 같은 카드를 동시에 두 번 눌러도 뒤에 온 쪽은 앞이 끝난 모습을 봐요.
        old = before and connection.execute(text(EVENTS + " AND e.id=:id FOR UPDATE OF e"),
                                            {"org": user.org_id, "id": before["event_id"]}).mappings().one_or_none()
        target = connection.execute(text(EVENTS + """ AND e.document_id=:document_id AND e.date=:date AND e.title=:title
            FOR UPDATE OF e"""), values).mappings().one_or_none()
        if before and (done := check_replaced(before, old, target, body)):
            return confirmed_item(dict(done))
        check_closed_day(user, body["closed"], bool(target and target["closed"]), bool(old and old["closed"]))
        event_id = connection.scalar(text("""
            INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,confirmed_by)
            VALUES (:org,:document_id,:title,:date,:end_date,:closed,:user)
            ON CONFLICT (org_id,document_id,date,title) DO UPDATE
              SET end_date=EXCLUDED.end_date, closed=EXCLUDED.closed, confirmed_by=EXCLUDED.confirmed_by,
                  confirmed_at=now()
            RETURNING id
        """), values)
        if old and old["id"] != event_id:
            connection.execute(text("DELETE FROM org_events WHERE id=:id AND org_id=:org"), {"id": old["id"], "org": user.org_id})
        row = connection.execute(text(EVENTS + " AND e.id=:id"), {"org": user.org_id, "id": event_id}).mappings().one()
        return confirmed_item(dict(row))


def remove(user, event_id, before=None):
    from app.modules.documents.ingest import in_scope

    with transaction() as connection:
        event = connection.execute(text("SELECT document_id,closed FROM org_events WHERE id=:id AND org_id=:org"),
                                   {"id": event_id, "org": user.org_id}).mappings().one_or_none()
    if event is None:
        scope._checked(user, None, False, "org_event", event_id)
    in_scope(user, event["document_id"])
    check_closed_day(user, event["closed"])
    with transaction() as connection:
        if before:
            now = connection.execute(text(EVENTS + " AND e.id=:id FOR UPDATE OF e"),
                                     {"org": user.org_id, "id": event_id}).mappings().one_or_none()
            if now is None:
                scope._checked(user, None, False, "org_event", event_id)
            if any(now[key] != value for key, value in before.items()):
                raise event_changed(now)
        connection.execute(text("DELETE FROM org_events WHERE id=:id AND org_id=:org"), {"id": event_id, "org": user.org_id})
