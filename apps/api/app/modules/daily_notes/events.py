"""알림장 상태 변경과 같은 트랜잭션에서 아이별 이력을 남긴다."""

from app.core.pii_fields import event_query, event_write
import json

from sqlalchemy import text

from app.core.log_policy import identifier
from app.core.request_id import active_trace_id


def edited_child_ids(connection, input_id):
    return set(connection.scalars(text("""
        SELECT n.child_id::text FROM daily_notes n
        WHERE n.input_id=:input AND n.status IN ('draft','needs_check')
          AND EXISTS (
              SELECT 1 FROM events e WHERE e.daily_note_id=n.id AND e.action='daily_note_edited')
    """), {"input": input_id}))


def record(connection, note, action, /, *, actor_id=None, from_status=None, **detail):
    event_write(connection, """
        INSERT INTO events (org_id, daily_note_id, actor_type, actor_id, action, from_status, to_status, detail,secure_detail)
        VALUES (:org, :note, :actor_type, :actor, :action, :from_status, :to_status, CAST(:detail AS jsonb),:secure_detail)
    """, {"org": note["org_id"], "note": note["id"], "action": action,
           "actor_type": "user" if actor_id else "agent", "actor": actor_id,
           "from_status": from_status, "to_status": note["status"],
           "detail": json.dumps({"trace_id": identifier(active_trace_id.get()), **detail})})


def run_state(connection, input_id):
    """A의 작업 시각·입력 판은 카드 편집판을 바꾸지 않는 실행 이력으로 복구한다."""
    state = {"input_version": 1}
    for action, actor, detail, at in connection.execute(event_query("""
        SELECT action,actor_id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at FROM events
        WHERE card_id IS NOT NULL AND detail->>'incident_id'=:key
          AND action IN ('agent_requeued','tool_called','held') ORDER BY id
    """), dict(key=str(input_id))):
        if action == "agent_requeued":
            state.update(draft_trigger=detail["trigger"], draft_queued_at=at, failure_reason=None)
            if actor:
                state.update(regenerated_by=str(actor), input_version=state["input_version"] + 1)
        elif action == "held":
            state["failure_reason"] = detail.get("failure_reason")
        state["draft_started_at"] = at
    return state
