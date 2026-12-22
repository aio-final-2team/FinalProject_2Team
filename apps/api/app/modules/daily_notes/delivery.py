"""반·날짜별 발송에서 현재 판의 보호자 알림만 조회하고 같은 행을 다시 예약한다."""

from sqlalchemy import text

from app.core import scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.modules.daily_notes import review
from app.modules.notifications import guardian_delivery


def _targets(conn, user, input_id, *, retry):
    entry = scope.note_input_in_scope(user, input_id, connection=conn)
    if not review.active(conn, input_id):
        raise ApiError(404, "NOT_FOUND")
    params = dict(org=user.org_id, batch=input_id, room=entry["classroom_id"])
    if retry:
        # 발송·정정과 같은 순서로 잠근 뒤 최신 판과 실패 여부를 다시 본다.
        conn.execute(text("SELECT id FROM daily_note_inputs WHERE org_id=:org AND id=:batch FOR UPDATE"), params)
    return conn.execute(text("""
        SELECT n.id,n.org_id,n.recipient_id,n.kind,n.status,n.attempts,n.subject_type,n.subject_id,
               n.request_id,n.card_id,u.role,u.is_active
        FROM daily_notes d JOIN children c ON (c.org_id,c.id)=(d.org_id,d.child_id)
        JOIN child_guardians g ON (g.org_id,g.child_id)=(c.org_id,c.id)
        JOIN users u ON (u.org_id,u.id)=(g.org_id,g.user_id)
        JOIN notifications n ON (n.org_id,n.recipient_id,n.subject_id)=(d.org_id,u.id,d.id)
        WHERE d.org_id=:org AND d.input_id=:batch AND d.status='sent'
          AND c.classroom_id=:room AND c.withdrawn_at IS NULL AND u.role='parent'
          AND n.subject_type='daily_note' AND n.sent_at IS NULL
          AND ((d.corrected_at IS NULL AND n.kind='note_sent'
                AND n.dedupe_key=concat('daily_note:',d.id,':',u.id))
            OR (d.corrected_at IS NOT NULL AND n.kind='note_corrected'
                AND n.dedupe_key=concat('daily_note_corrected:',d.id,':',d.version,':',u.id)))
    """ + ("""
        AND n.status='failed' AND u.is_active ORDER BY n.id
        FOR UPDATE OF n FOR SHARE OF u,g,c
    """ if retry else " AND n.status IN ('pending','failed')")), params).mappings().all()


def status(user, input_id):
    with transaction() as conn:
        rows = _targets(conn, user, input_id, retry=False)
        return guardian_delivery.counts(rows)


def retry(user, input_id):
    with transaction() as conn:
        rows = _targets(conn, user, input_id, retry=True)
        if rows:
            conn.execute(text("""
                UPDATE notifications SET status='pending',attempts=0,last_error=NULL,next_attempt_at=now()
                WHERE org_id=:org AND id=ANY(:ids) AND status='failed'
            """), dict(org=user.org_id, ids=[r["id"] for r in rows]))
            for row in rows:
                guardian_delivery.record(conn, row, "requeued", row["attempts"], actor_id=user.id)
        return {"requeued_count": len({r["recipient_id"] for r in rows})}
