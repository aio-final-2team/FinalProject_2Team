"""앱 안 알림을 발송 처리해요. 행 잠금과 발송 상태를 같은 트랜잭션에 두고, 휴대폰 알림은 커밋한 뒤에 보내요."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from app.modules.notifications import guardian_delivery
from app.core.db import transaction
from app.core.consultation_alerts import ENDING, EXTENDED, KINDS, STARTING, alerts, notification_key
from app.core.schedule import IMMEDIATE_KINDS, KST, deliver_after
from app.modules.notifications import audit, push
from app.modules.notifications.notifications import CALENDAR_ACCESS, REQUEST_ACCESS

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
RETRY_SECONDS = 60


def _failure(connection, notification, code, attempts):
    guardian_delivery.record(connection, notification, "failed", attempts, code)
    connection.execute(text("""
        INSERT INTO events(org_id,request_id,card_id,daily_note_id,actor_type,action,detail)
        VALUES (:org,:request,:card,:note,'system','tool_failed',
                jsonb_build_object('notification_id',CAST(:id AS bigint),'code',CAST(:code AS text),
                                   'attempts',CAST(:attempts AS integer)))
    """), {"org": notification["org_id"], "request": notification["request_id"],
           "card": notification["card_id"], "note": notification["subject_id"]
           if notification["subject_type"] == "daily_note" else None,
           "id": notification["id"], "code": code, "attempts": attempts})
    if attempts >= MAX_ATTEMPTS or code == "RECIPIENT_UNAVAILABLE":
        connection.execute(text("""
            UPDATE cards SET draft=draft || jsonb_build_object('notify_failed',true)
            WHERE id=:card AND org_id=:org
        """), {"card": notification["card_id"], "org": notification["org_id"]})


def _deliver(connection, notification, now):
    # 외부 전송은 없어요. sent 표시까지 같은 DB 트랜잭션으로 묶어요.
    connection.execute(text("""
        UPDATE notifications SET status='sent',sent_at=:now,attempts=attempts+1,last_error=NULL
        WHERE id=:id
    """), {"id": notification["id"], "now": now})
    guardian_delivery.record(connection, notification, "sent", notification["attempts"] + 1)


def deliver_pending(now=None):
    now = now or datetime.now(KST)
    sent = 0
    with transaction() as connection:
        rows = connection.execute(text(f"""
            SELECT n.*,u.role,u.is_active,r.risk_level,r.risk_category,r.type AS request_type,
                   ({CALENDAR_ACCESS} AND {REQUEST_ACCESS}) AS accessible
            FROM notifications n JOIN users u ON (u.id,u.org_id)=(n.recipient_id,n.org_id)
            LEFT JOIN requests r ON (r.id,r.org_id)=(n.request_id,n.org_id)
            WHERE n.status='pending' AND n.attempts<:max
              AND n.deliver_after<=:now AND n.next_attempt_at<=:now+interval '5 seconds'
            ORDER BY n.deliver_after,n.id LIMIT 100 FOR UPDATE OF n SKIP LOCKED
        """), {"now": now, "max": MAX_ATTEMPTS}).mappings().all()
        for row in rows:
            if not row["accessible"]:
                connection.execute(text("DELETE FROM notifications WHERE id=:id"), {"id": row["id"]})
                continue
            due = None
            if row["kind"] in KINDS:
                bookings = [dict(b) for b in connection.execute(text("""
                    SELECT b.*,lower(b.period) AS start,upper(b.period) AS scheduled_end,
                           coalesce(b.expected_end_at,upper(b.period)) AS end
                    FROM consultation_bookings b JOIN requests r ON (r.id,r.org_id)=(b.request_id,b.org_id)
                    WHERE b.org_id=:org AND b.status='confirmed' AND r.status='sent_or_booked'
                      AND r.type='consultation' AND coalesce(b.expected_end_at,upper(b.period))>:now
                      AND lower(b.period)<:now+interval '1 day'
                """), {"org": row["org_id"], "now": now}).mappings()]
                due = next((kind for b, kind, until in alerts(bookings, now)
                            if notification_key(b, kind, until, row["recipient_id"]) == row["dedupe_key"]), None)
            if row["kind"] in KINDS and due is None:
                connection.execute(text("""
                    UPDATE notifications SET status='held',last_error='CONSULTATION_ENDED' WHERE id=:id
                """), {"id": row["id"]})
                from app.modules.requests.events import record
                record(connection, {"org_id": row["org_id"], "id": row["request_id"]}, "consultation_reminded",
                       notification_id=row["id"], outcome="expired")
                guardian_delivery.record(connection, row, "held", row["attempts"], "CONSULTATION_ENDED")
                continue
            if not row["is_active"]:
                connection.execute(text("""
                    UPDATE notifications SET status='failed',last_error='RECIPIENT_UNAVAILABLE' WHERE id=:id
                """), {"id": row["id"]})
                _failure(connection, row, "RECIPIENT_UNAVAILABLE", row["attempts"])
                continue
            after = now if due in (ENDING, EXTENDED, STARTING) or row["kind"] in IMMEDIATE_KINDS else deliver_after(
                now, row["role"], row["risk_level"], row["risk_category"], request_type=row["request_type"],
                user_id=row["recipient_id"], connection=connection)
            if after > now:
                connection.execute(text("UPDATE notifications SET next_attempt_at=:after WHERE id=:id"),
                                   {"id": row["id"], "after": after})
                audit.deferred(connection, row, now, after, row["attempts"])
                continue
            try:
                with connection.begin_nested():
                    _deliver(connection, row, now)
                sent += 1
            except Exception as error:
                attempts = row["attempts"] + 1
                retry_at = now + timedelta(seconds=RETRY_SECONDS * 2 ** (attempts-1))
                after = retry_at if row["kind"] in (ENDING, STARTING, *IMMEDIATE_KINDS) else deliver_after(
                    retry_at, row["role"], row["risk_level"], row["risk_category"], request_type=row["request_type"],
                    user_id=row["recipient_id"], connection=connection)
                code = audit.failure_code(error)
                connection.execute(text("""
                    UPDATE notifications SET attempts=:attempts,last_error=:code,
                        status=:status,next_attempt_at=:after WHERE id=:id
                """), {"id": row["id"], "attempts": attempts, "after": after, "code": code,
                       "status": "failed" if attempts >= MAX_ATTEMPTS else "pending"})
                _failure(connection, row, code, attempts)
                if attempts < MAX_ATTEMPTS:
                    audit.deferred(connection, row, retry_at, after, attempts)
    # 커밋한 뒤에 보내요. 구글 호출은 트랜잭션 밖이라 실패해도 앱 안 알림에는 영향이 없어요.
    try:
        push.send_recent(now)
    except Exception as error:
        log.warning("push skipped error=%s", type(error).__name__)
    return sent
