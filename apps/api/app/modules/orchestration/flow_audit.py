"""저장된 배정 판과 검토를 기준으로 누락과 인계를 구분한다."""

from dataclasses import replace
from sqlalchemy.engine.result import result_tuple
from uuid import UUID

from sqlalchemy import Connection
from app.core.pii_fields import event_query

from app.core.log_policy import RECORD_ONLY, is_debug
from app.modules.orchestration.interfaces import Incident, final_check
from app.modules.requests import events


def step(sequence, tools, name, error):
    valid = isinstance(name, str) and name in tools
    sequence.append(dict(tool=name if valid or name == "model" else "invalid", result=error or "ok"))


def measured(result, model, steps, exhausted):
    detail = dict(steps_used=len(steps), tool_mode="fixed" if model is None else "model", limit_hit=exhausted)
    for index, call in enumerate(steps, 1):
        if call["result"] != "ok":
            detail.update(failed_step=index, error_type=call["result"])
    if is_debug():
        detail["tool_sequence"] = steps
    return replace(result, audit=detail)


def checked(result, checker):
    return result if checker is final_check else replace(result, audit=dict(result.audit, check_ran=True))


def stopped(result, stop):
    if stop.code == "H7":
        return dict(result.audit, excluded=True)
    if stop.code == "H6" and stop.skip_worker:
        return dict(result.audit, code="H6", urgency="urgent")
    return result.audit


def item_detail(row, result):
    fields = dict(role=row["role"], incident_id=str(row["incident_id"]), input_version=row["input_version"],
                  steps_used=0, tool_mode="skipped", limit_hit=False)
    fields.update(result.audit)
    if not is_debug():
        fields.pop("tool_sequence", None)
    fields["manual"] = any(c.purpose == "manual" for c in result.cards)
    return fields


def summarize(conn: Connection, org_id: UUID, incident: Incident) -> None:
    from app.modules.cards.reviews import reviews
    rid = incident.source_id if incident.source_kind == "request" else None
    rows = conn.execute(event_query("""
        SELECT d.id, d.status, jsonb_build_object('detail',coalesce(e.detail,'{}'::jsonb),'secure_detail',e.secure_detail) AS detail, EXISTS (
            SELECT FROM agent_holds h WHERE h.org_id=d.org_id AND h.dispatch_id=d.id AND h.released_at IS NULL
        ) AS held
        FROM agent_dispatch d LEFT JOIN LATERAL (
            SELECT detail,secure_detail FROM events WHERE org_id=d.org_id AND action='checked'
              AND request_id IS NOT DISTINCT FROM CAST(:rid AS uuid)
              AND detail->>'dispatch_id'=d.id::text AND detail ? 'dispatch_status' ORDER BY id DESC LIMIT 1
        ) e ON true WHERE d.org_id=:org AND incident_id=:incident AND input_version=:version AND seq IS NOT NULL
    """), dict(org=org_id, rid=rid, incident=incident.incident_id, version=incident.input_version)).all()
    if not rows or any(r.status == "open" for r in rows):
        return
    role_calls = {}
    for r in rows:
        if r.detail and "role" in r.detail:
            role_calls[r.detail["role"]] = role_calls.get(r.detail["role"], 0) + r.detail["steps_used"]
    checked = [r.detail for r in rows if (r.detail or {}).get("check_ran")]
    counts = {key: sum(d[key] for d in checked) if checked and all(type(d.get(key)) is int for d in checked) else None
              for key in ("rework_count", "unresolved_count")}
    excluded = [r for r in rows if (r.detail or {}).get("excluded")]
    held = sum(r.held for r in rows)
    handoff = any(r.status == "escalated" or (r.detail or {}).get("manual") for r in rows)
    missing = sum(r.status == "done" and r not in excluded and not reviews(conn, org_id, r.id) for r in rows)
    events.record(conn, dict(id=rid, org_id=org_id), "checked", design="a", started_design="a",
                  trace_id=incident.trace_id, incident_id=str(incident.incident_id), input_version=incident.input_version,
                  role_calls=dict(role_calls), expected_count=len(rows), missing_count=missing, excluded_count=len(excluded), held_count=held,
                  completed_count=int(not (held or handoff or missing)), handoff_count=int(handoff),
                  check_ran=bool(checked), **counts, **RECORD_ONLY)


def classification(fields, proposal):
    from app.modules.requests.supervisor import LEVEL

    level, urgency = fields.get("risk_level"), fields.get("urgency")
    level = level if isinstance(level, str) and level in LEVEL else None
    urgency = urgency if urgency in ("normal", "urgent") else None
    proposed = value if isinstance(proposal, dict) and isinstance(value := proposal.get("risk_level"), str) and value in LEVEL else None
    raised = LEVEL[level] > LEVEL[proposed] if proposed and level in LEVEL else None
    return dict(proposed_risk_level=proposed, initial_risk_level=level, code_raised=raised,
                urgency=urgency, code="H6" if urgency == "urgent" or level in ("urgent", "uncertain") else None)


def reclassified(conn, req):
    initial = conn.scalar(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE org_id=:org_id AND request_id=:id
                                AND action='classified' ORDER BY id LIMIT 1"""), req) or {}
    return dict(initial_risk_level=initial.get("initial_risk_level"), final_risk_level=req["risk_level"],
                proposed_risk_level=initial.get("proposed_risk_level"), code_raised=initial.get("code_raised"))


def legacy(handoff):
    return dict(design="legacy", started_design="legacy", expected_count=None, missing_count=None,
                completed_count=int(not handoff), handoff_count=int(bool(handoff)))


def outcomes(conn, org_id):
    """재전달·재점검이 있어도 한 요청의 마지막 판만 센다."""
    latest = {}
    for request, detail in conn.execute(event_query("""
        SELECT request_id,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
        WHERE org_id=:org AND request_id IS NOT NULL AND detail ? 'started_design' ORDER BY request_id,id DESC
    """), dict(org=org_id)):
        latest.setdefault(request, detail)
    groups = {}
    for detail in latest.values():
        row = groups.setdefault(detail['started_design'], dict(design=detail['started_design'], completed_count=0, handoff_count=0))
        for key in ('completed_count', 'handoff_count'):
            row[key] += detail[key]
    row = result_tuple(("design", "completed_count", "handoff_count"))
    return [row((value["design"], value["completed_count"], value["handoff_count"]))._mapping for value in groups.values()]
