"""보호자에게 보낸 앱 안 알림 결과. 기존 요청·카드의 공개 이력에는 섞지 않는다."""

import json

from app.core.pii_fields import event_query, event_write

from app.core.log_policy import best_effort, identifier
from app.core.request_id import active_trace_id


def counts(rows):
    # 한 보호자가 형제의 알림장을 여러 개 받아도 화면에는 한 명으로 센다.
    failed = {r["recipient_id"] for r in rows if r["status"] == "failed"}
    pending = {r["recipient_id"] for r in rows if r["status"] == "pending"}
    active = {r["recipient_id"] for r in rows if r["is_active"]}
    return dict(failed_count=len(failed), pending_count=len(pending), retryable_count=len(failed & active))


def detail(row, outcome, attempts, code=None, *, previous=0):
    # 큐의 attempts는 수동 재발송마다 0으로 돌아간다. 재등록 한 번은 다음 시도에 포함한다.
    retries = previous + max(0, attempts - 1) + int(outcome == "requeued")
    return dict(tool="guardian_delivery", target_id=row["id"], recipient_id=str(row["recipient_id"]),
                kind=row["kind"], request_id=str(row["request_id"]) if row["request_id"] else None,
                card_id=str(row["card_id"]) if row["card_id"] else None,
                outcome=outcome, attempts=attempts, retries=retries, code=code,
                trace_id=identifier(active_trace_id.get()) or f"notification:{row['id']}")


@best_effort
def record(conn, row, outcome, attempts, code=None, *, actor_id=None):
    if row["role"] != "parent":
        return
    # 알림의 롤백에는 함께 따르되, 기록 오류를 발송 실패로 오인하지 않게 한다.
    with conn.begin_nested():
        _write(conn, row, outcome, attempts, code, actor_id)


def _write(conn, row, outcome, attempts, code, actor_id):
    note = row["subject_id"] if row["subject_type"] == "daily_note" else None
    previous = 0
    if note:
        previous = next((d['retries'] for d in conn.scalars(event_query("""
            SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE org_id=:org AND daily_note_id=:note AND detail->>'tool'='guardian_delivery'
              AND detail->>'target_id'=:target ORDER BY id DESC
        """), dict(org=row["org_id"], note=note, target=str(row["id"]))) if d.get('outcome') == 'requeued'), 0)
    data = detail(row, outcome, attempts, code, previous=previous)
    event_write(conn, """
        INSERT INTO events(org_id,daily_note_id,actor_type,actor_id,action,from_status,to_status,detail,secure_detail)
        SELECT org_id,:note,:actor_type,:actor,'tool_called',:before,status,CAST(:detail AS jsonb),:secure_detail
        FROM notifications WHERE org_id=:org AND id=:id
    """, dict(org=row["org_id"], id=row["id"], note=note, actor_type="user" if actor_id else "system",
               actor=actor_id, before=row["status"], detail=json.dumps(data)))
