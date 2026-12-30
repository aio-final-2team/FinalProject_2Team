"""모의 검토함. 요청·결정·재점검은 같은 잠금 아래에서 한 번만 반영한다."""

from uuid import UUID, uuid4

from agents.compare.holds import classification
from app.modules.cards import audit as review_audit
from app.api.schemas.agent_reviews import ReviewResult
from app.core.constants import CARE_REQUEST_TYPES
from app.core.errors import ApiError
from app.mock import store
from app.modules.cards.reviews import review_payload
from app.modules.orchestration import review_actions as policy
from app.modules.requests.commands import followup_allowed


def add(org_id, classroom_id, assignee_id, kind, purpose, work_type, source_kind, source_id, payload, holds=None):
    key = uuid4()
    req = store.get_request(source_id) if source_kind == "request" else None
    store.state().agent_reviews[key] = dict(
        id=key, version=1, org_id=org_id, classroom_id=classroom_id, assignee_id=assignee_id,
        kind=kind, purpose=purpose, work_type=work_type, source_kind=source_kind, source_id=str(source_id),
        status="pending" if assignee_id else "unassigned", payload=review_payload(kind, payload), holds=holds or {},
        card_id=None, consultation_note_id=source_id if kind == "consult_summary" else None,
        request_type=req.type if req else None, followup_request_id=None, decisions={}, confirmed=False,
        input_version=store.messages_of(req.id)[-1].id if req else None, stale=False, dispatch_status="done")
    return key


def report_scope(req, notice):
    report_human(req, classification({"out_of_scope_kind": notice}))


def report_human(req, stop):
    add(req.org_id, req.classroom_id, store.director_of(req.org_id), "director_report", "human",
        req.type, "request", req.id, {"summary": stop.reason}, {stop.code: {"reason": stop.reason}})
    if req.type == "consultation":
        store.add_event(req, "escalated", actor_type="agent", agent_name="supervisor", reason=stop.code)


def consultation_correction(req, event):
    """바로 전 보호자 글의 지목·위험 보고를 대체할 때만 대화를 돌려준다."""
    messages = [m for m in store.messages_of(req.id) if m.sender_id == req.requester_id and m.sender_role == "parent"]
    if (len(messages) < 2 or event.actor_id != req.requester_id
            or messages[-1].id != event.detail.get("message_id")):
        return None
    report = next((row for row in reversed(store.state().agent_reviews.values())
                   if row["org_id"] == req.org_id and row["classroom_id"] == req.classroom_id
                   and row["source_kind"] == "request" and row["source_id"] == str(req.id)
                   and row["work_type"] == req.type and row["kind"] == "director_report"
                   and row["purpose"] == "human"), None)
    if report and report["input_version"] == messages[-2].id and report["holds"].keys() & {"H6", "H7"}:
        return messages
    return None


def _current(row):
    if row["source_kind"] == "request":
        req = store.get_request(UUID(row["source_id"]))
        child = store.state().children.get(req.child_id) if req else None
        row["child_name"] = child.display_name if child else None
        row["risk_level"] = req.risk_level if req else None
        row["request_preview"] = policy.request_preview(req.body, row.get("evidence_start"), row.get("evidence_end")) if req else None
        row["request_text"] = (policy.request_text(req.body, row.get("evidence_start"), row.get("evidence_end"),
                                                   full=row.get("purpose") == "notice") if req else None)
        # 담임이 이어 가야 하는 부탁은 새 글이 와도 남는다(orchestration.store.ASK와 같은 기준).
        row["ask"] = bool(req and row["kind"] != "director_report" and followup_allowed(req.type, row["work_type"])
                          and (row["work_type"], req.type) != ("inquiry", "complaint"))
        row["passed"] = bool(req) and any(m.sender_role == "parent" and m.id > row["input_version"] for m in store.messages_of(req.id))
        row["stale"] = (not req or req.org_id != row["org_id"] or req.classroom_id != row["classroom_id"]
                        or (row["work_type"] in (None, req.type) and (
                            req.status in ("completed", "rejected")
                            or (req.type in CARE_REQUEST_TYPES and req.status != "received")))
                        or row["passed"] and not row["ask"])
    if row["source_kind"] == "event_check":
        doc = store.state().documents.get(UUID(row["source_id"]))
        row["document_id"] = doc.id if doc and doc.org_id == row["org_id"] else None
        row["document_title"] = doc.title if doc and doc.org_id == row["org_id"] else ""
    return row


def listing(user, kind, classroom_id, page, size):
    with store._lock:
        rows = (_current(r) for r in reversed(store.state().agent_reviews.values()) if r["org_id"] == user.org_id)
        return policy.page_of(user, store.classroom_ids_of(user.id), rows, kind, classroom_id, page, size)


def decide(user, review_id, body):
    with store._lock:
        row = store.state().agent_reviews.get(review_id)
        if not row or not policy.visible(user, store.classroom_ids_of(user.id), row):
            raise ApiError(404, "NOT_FOUND")
        key = user.id, body.version, body.action
        if key in row["decisions"]:
            return row["decisions"][key]
        policy.validate(user, _current(row), body)
        if body.action == "create_followup":
            req = store.request_in_scope(user, UUID(row["source_id"]))
            parent = store.get_user(req.requester_id)
            child = store.state().children.get(req.child_id)
            if (not parent or not parent.is_active or parent.role != "parent" or parent.org_id != user.org_id
                    or not child or child.classroom_id != req.classroom_id):
                raise ApiError(404, "NOT_FOUND")
            message = next((m for m in store.messages_of(req.id) if m.id == row["input_version"]), None)
            if not message or message.sender_id != parent.id or message.sender_role != "parent":
                raise ApiError(409, "INVALID_TRANSITION")
            quote = message.body[slice(*row["evidence_span"])] if "evidence_span" in row else message.body
            linked, _ = store.create_request(parent, client_request_id=f"followup:{req.id}:{review_id}",
                                             type=row["work_type"], body=quote,
                                             child_id=req.child_id, previous_request_id=None, trace_id=None)
            row["followup_request_id"] = linked.id
            row["holds"].clear()
        elif body.action == "recheck":
            row["dispatch_status"] = "open"
        elif policy.can_release_risk(user, row):
            row["holds"].clear()
        row["confirmed"] = body.action != "recheck"
        row["version"] += 1
        result = ReviewResult(id=review_id, version=row["version"], action=body.action,
                              followup_request_id=row["followup_request_id"])
        store.add_event(None, "checked", actor_type="user", actor_id=user.id, org_id=user.org_id,
                        review_id=str(review_id), review_action=body.action, **review_audit.reason(body))
        row["decisions"][key] = result
        req = store.get_request(UUID(row["source_id"])) if row["source_kind"] == "request" else None
        if (body.action != "recheck" and req and (req.type, req.intent, req.status) == ("inquiry", "notice", "awaiting_review")
                and all(card.status in ("done", "rejected") for card in store.cards_of(req.id))
                and not any(policy.active(_current(other)) for other in store.state().agent_reviews.values()
                            if other["source_kind"] == "request" and str(other["source_id"]) == str(req.id))):
            store.set_request_status(req, "completed", action="completed", actor_type="user", actor_id=user.id)
        return result
