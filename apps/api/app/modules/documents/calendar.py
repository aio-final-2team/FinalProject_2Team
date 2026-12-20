"""같은 기관의 일정 조회와 자료 활성화 시 교사 알림 갱신."""

from datetime import datetime

from sqlalchemy import text

from app.core.pii_fields import pii_text, decode_value

from app.core.calendar import items, reminders
from app.core.db import transaction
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
        connection.execute(pii_text("""
            INSERT INTO notifications(org_id,recipient_id,kind,title,body,dedupe_key,deliver_after,next_attempt_at)
            VALUES (:org,:recipient_id,:kind,:title,:body,:dedupe_key,:deliver_after,:deliver_after)
            ON CONFLICT (dedupe_key) DO NOTHING
        """, writes={"title": "notifications.title", "body": "notifications.body"}), [dict(row, org=org) for row in plan.values()])


def listing(user, start, end):
    with transaction() as connection:
        rows = connection.execute(pii_text("""
            SELECT d.*, ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
                             WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id)) AS classroom_ids,
                   coalesce((SELECT jsonb_agg(jsonb_build_object('chunk_index',ch.chunk_index,
                       'location',ch.location,'content',ch.content) ORDER BY ch.chunk_index)
                       FROM document_chunks ch WHERE (ch.document_id,ch.org_id)=(d.id,d.org_id)), '[]') AS chunks
            FROM documents d WHERE d.org_id=:org AND d.status='active' AND d.ingest_status='succeeded'
              AND d.doc_type IN ('schedule','notice') ORDER BY d.id
        """, reads=('documents.title', 'documents.source_url')), {"org": user.org_id}).mappings().all()
        rows = [dict(row) | {"chunks": [dict(chunk) | {"location": decode_value(chunk["location"], "document_chunks.location"),
                                                                "content": decode_value(chunk["content"], "document_chunks.content")}
                                       for chunk in row["chunks"]]} for row in rows]
        return items(user, rows, start, end)
