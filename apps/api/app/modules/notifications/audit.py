"""알림 본문이나 예외 메시지 없이 원인과 다음 시각만 남긴다."""

from sqlalchemy import exc

from app.core.log_policy import identifier
from app.core.request_id import active_trace_id, log_failure


def failure_code(error):
    if isinstance(error, (TimeoutError, exc.TimeoutError)):
        return "DELIVERY_TIMEOUT"
    if isinstance(error, (ConnectionError, exc.DisconnectionError)) or (
            isinstance(error, exc.DBAPIError) and error.connection_invalidated):
        return "DELIVERY_CONNECTION"
    if isinstance(error, exc.OperationalError):
        return "DELIVERY_OPERATIONAL"
    if isinstance(error, exc.IntegrityError):
        return "DELIVERY_INTEGRITY"
    log_failure(error, "notification_delivery")
    return "DELIVERY_FAILED"


def deferred(conn, row, scheduled, after=None, attempts=0):
    from app.modules.requests.events import record

    if row is None:  # 중복 키로 INSERT가 생략됐다.
        return
    if after is None:
        after = row["deliver_after"]
    # 재시도 유예로 같은 알림을 몇 초 일찍 다시 잡아도 실제 미뤄진 경우만 센다.
    if after <= scheduled or after <= row.get("next_attempt_at", scheduled):
        return
    record(conn, dict(org_id=row["org_id"], id=None), "notification_deferred",
           notification_id=row["id"], code="OUTSIDE_WORK_HOURS", attempts=attempts,
           scheduled_at=scheduled.isoformat(), next_attempt_at=after.isoformat(),
           trace_id=identifier(active_trace_id.get()))
