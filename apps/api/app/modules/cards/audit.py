"""검토 결정과 교체 전 판을 업무 트랜잭션에 기록한다."""

from app.core.pii_fields import event_query, pii_json

from app.core.log_policy import RECORD_ONLY, fingerprint
from app.modules.requests import events


def release(code):
    return code if code in ("confirm", "supplies_checked", "reply_rechecked", "risk_reclassified", "director_instruction") else "manual"


def reason(body):
    return dict(reason_code=body.reason_code, reason_fingerprint=fingerprint(body.reason_text) if body.reason_text else None)


def decision(conn, req, user, body, draft_version, result, **extra):
    actor = dict(actor_type="user", actor_id=user.id, review_id=str(result.id))
    events.record(conn, req or dict(org_id=user.org_id, id=None), "checked", **actor, **reason(body),
                  review_version=body.version, draft_version=draft_version,
                  review_action=body.action, review_result=result.model_dump(mode="json"), **extra, **RECORD_ONLY)
    if req and body.action == "confirm" and body.reason_code == "admin_referral":
        routed = any(d.get('route_code') == 'admin' for d in conn.scalars(event_query("""
            SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE org_id=:org_id AND request_id=:id AND action='assigned'
        """), req))
        if not routed:
            events.record(conn, req, "assigned", **actor, route_code="admin", **RECORD_ONLY)


def recovered(conn, rows):
    keys = []
    for row in rows:
        events.record(conn, dict(org_id=row["org_id"], id=row["source_id"] if row["source_kind"] == "request" else None), "dispatch_recovered",
                      dispatch_id=str(row["id"]), trace_id=row["trace_id"],
                      attempt=row["attempt"], previous_attempt=row["attempt"] - 1, **RECORD_ONLY)
        keys.append(row["id"])
    return keys


def redraft(conn, req, row):
    events.record(conn, req or dict(org_id=row["org_id"], id=None), "review_redrafted",
                  review_id=str(row["id"]), prev_payload_hash=fingerprint(row["payload"])["sha"],
                  version_from=row["version"], version_to=row["version"] + 1, **RECORD_ONLY)


def redraft_card(conn, req, args):
    for row in conn.execute(pii_json("""
        SELECT id, org_id, payload, version FROM agent_reviews WHERE org_id=:org AND card_id=:id
          AND status IN ('pending','unassigned') ORDER BY id FOR NO KEY UPDATE
    """, reads=("agent_reviews.payload",)), args).mappings():
        redraft(conn, req, row)
