"""배정의 논리 검토를 먼저 확보하고 같은 트랜잭션에서 실제 카드와 연결한다."""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents.graphs.role_policy import WRITE_KINDS
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from app.modules.cards import audit as review_audit
from app.core import scope, users
from app.core.errors import ApiError
from app.modules.cards import ports
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft
from app.modules.requests import events


def reviews(conn: Connection, org_id: UUID, dispatch_id: UUID) -> list[dict]:
    return [dict(row) for row in conn.execute(text("""
        SELECT * FROM agent_reviews WHERE org_id=:org AND dispatch_id=:id ORDER BY created_at,id
    """), dict(org=org_id, id=dispatch_id)).mappings()]


def public_kind(item, kind):
    return "reply_draft" if item["work_type"] == "consultation" and kind == "needs_info" else kind


def review_payload(kind, payload):
    if kind in ("consult_summary", "daily_note"):
        return {}
    # 원문·대본·얼굴 분석 자료와 중첩 객체를 공용 검토표로 옮기지 않는다.
    result = {k: payload[k] for k in ("text", "reason", "summary", "event_key", "risk_reason") if isinstance(payload.get(k), str)}
    ids = payload.get("evidence_ids")
    if isinstance(ids, list) and all(type(i) in (int, str) for i in ids):
        result["evidence_ids"] = ids
    masked = mask_nested(result)
    if kind == "reply_draft" and "text" in result:
        from agents.graphs.answer import exposes

        # 답 글에 인용한 공식 자료의 전화번호만 있으면 그 글은 그대로 둔다. 다른 칸은 늘 가린다.
        quoted = [dict(entry, content=entry["quote"]) for entry in payload.get("evidence") or () if entry.get("quote")]
        masked["text"] = mask_sensitive(result["text"], phones=not exposes(payload, quoted))
    return masked


def _target(conn, org_id, dispatch_id):
    initial = ports.dispatch(conn, org_id, dispatch_id)
    rid = ports.request_id(initial)
    req = ports.request(conn, org_id, rid, lock=True) if rid else None
    item = ports.dispatch(conn, org_id, dispatch_id, lock=True)
    if item["org_id"] != org_id or item["seq"] is None or ports.request_id(item) != rid:
        raise ApiError(409, "INVALID_TRANSITION")
    if req and (req["org_id"], req["classroom_id"], req["child_id"]) != (
            org_id, item["classroom_id"], item["child_id"]):
        raise ApiError(404, "NOT_FOUND")
    return item, req


def close_ask(conn: Connection, req: dict, dispatch_id: UUID, why: str) -> None:
    """보호자가 새 글에서 거두었거나(withdrawn) 바꾼(changed) 부탁을 담임 목록에서 닫는다. 그 사이 담임이 이어 갔으면 그대로 둔다.

    접수는 호출자가 먼저 잠근다. '이어 가기'도 접수부터 잠그므로 둘 중 하나만 된다."""
    org_id = req["org_id"]
    item = ports.dispatch(conn, org_id, dispatch_id, lock=True)
    if item["followup_request_id"] or not store.is_ask(conn, org_id, dispatch_id, still_open=True):
        return
    if conn.execute(text("""
        UPDATE agent_reviews SET status='rejected',version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND dispatch_id=:id AND kind<>'director_report' AND status IN ('pending','unassigned')
    """), dict(org=org_id, id=dispatch_id)).rowcount:
        events.record(conn, req, "checked", actor_type="agent", agent_name="supervisor",
                      dispatch_id=str(dispatch_id), ask_closed=why)


def reject_dispatches(conn: Connection, org_id: UUID, dispatch_ids: list[UUID]) -> None:
    """배정 ID 목록의 미처리 검토를 반려 상태로 닫는다."""
    if not dispatch_ids:
        return
    conn.execute(text("""
        UPDATE agent_reviews SET status='rejected',version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND dispatch_id=ANY(CAST(:ids AS uuid[]))
          AND status IN ('pending','in_review','unassigned','on_hold')
    """), dict(org=org_id, ids=list(dispatch_ids)))


def _references(conn, item, draft, child):
    if draft.kind not in WRITE_KINDS[item["work_type"]] and draft.kind != "director_report":
        raise ApiError(409, "INVALID_TRANSITION")
    if child != item["child_id"] and (item["child_id"] or draft.kind != "daily_note"):
        raise ApiError(404, "NOT_FOUND")
    if (draft.kind == "consult_summary") != bool(draft.consultation_note_id):
        raise ApiError(409, "INVALID_TRANSITION")
    if draft.consultation_note_id and (not item["teacher_id"] or str(draft.consultation_note_id) != str(item["source_id"])):
        raise ApiError(404, "NOT_FOUND")
    if draft.daily_note_id or draft.kind == "daily_note":
        teacher = users.get_user(item["teacher_id"], conn)
        if draft.kind != "daily_note" or not teacher or not teacher.is_active or teacher.org_id != item["org_id"]:
            raise ApiError(404, "NOT_FOUND")
        batch = scope.note_input_in_scope(teacher, UUID(str(item["source_id"])), connection=conn)
        if batch["classroom_id"] != item["classroom_id"] or bool(child) != bool(draft.daily_note_id):
            raise ApiError(404, "NOT_FOUND")
        if child:
            note = scope.note_in_scope(teacher, draft.daily_note_id, connection=conn)
            if (note["input_id"], note["child_id"]) != (batch["id"], child):
                raise ApiError(404, "NOT_FOUND")


def reserve(conn, org_id, dispatch_id, draft):
    if not isinstance(draft.payload, dict) or not isinstance(draft.purpose, str) or not draft.purpose.strip():
        raise ApiError(422, "VALIDATION_FAILED")
    item, req = _target(conn, org_id, dispatch_id)
    child = draft.child_id or item["child_id"]
    _references(conn, item, draft, child)
    assignee = item["teacher_id"]
    question = req and item["work_type"] == req["type"] == "consultation" and (
        draft.kind == "needs_info" or (draft.kind == "consult_slots" and draft.purpose == "manual")
    ) and not store.is_ask(conn, org_id, dispatch_id)
    if question:
        assignee = req["assignee_id"]
    elif (req and req["type"] in ("inquiry", "complaint") and item["work_type"] == req["type"]
          and draft.kind == "reply_draft" and draft.purpose == "manual" and conn.scalar(text("""
              SELECT EXISTS (SELECT FROM events WHERE org_id=:org AND request_id=:rid AND action='assigned'
                AND detail->>'dispatch_id'=:key AND detail->'flags'->>'by_hand'='fee')
          """), dict(org=org_id, rid=req["id"], key=str(item["id"])) )):
        assignee = conn.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1 FOR SHARE
        """), dict(org=org_id))
    elif draft.kind == "director_report" and item["work_type"] not in ("consult_prep", "consult_summary"):
        assignee = conn.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1 FOR SHARE
        """), dict(org=org_id))
    payload = review_payload(draft.kind, draft.payload)
    values = dict(item, child=child, kind=draft.kind, purpose=draft.purpose, assignee=assignee,
                  state="pending" if assignee else "unassigned", daily=draft.daily_note_id,
                  consultation=draft.consultation_note_id, payload=json.dumps(payload))
    row = conn.execute(text("""
        INSERT INTO agent_reviews (org_id,dispatch_id,incident_id,input_version,seq,classroom_id,child_id,role,
                                   assignee_id,kind,purpose,status,payload,daily_note_id,consultation_note_id)
        VALUES (:org_id,:id,:incident_id,:input_version,:seq,:classroom_id,:child,:role,:assignee,:kind,:purpose,
                :state,CAST(:payload AS jsonb),:daily,:consultation)
        ON CONFLICT DO NOTHING RETURNING *
    """), values).mappings().one_or_none()
    if question and draft.purpose == "manual":
        from app.modules.requests import commands as intake

        # 검토를 확보하는 동안 끝난 교체까지 반영한다. link가 카드와 같은 담당·상태로 검토를 확정한다.
        assignee = intake.assigned_teacher(conn, req, lock=True)
        if assignee != req["assignee_id"]:
            intake.assign(conn, org_id, req["id"], assignee)
            req["assignee_id"] = assignee
            values.update(assignee=assignee, state="pending" if assignee else "unassigned")
            if row:
                row = dict(row, assignee_id=assignee, status=values["state"])
    if row:
        return item, req, row
    row = conn.execute(text("""
        SELECT * FROM agent_reviews WHERE org_id=:org_id AND dispatch_id=:id AND kind=:kind AND purpose=:purpose
          AND child_id IS NOT DISTINCT FROM CAST(:child AS uuid)
    """), values).mappings().one_or_none()
    if not row:
        raise ApiError(409, "INVALID_TRANSITION")
    card = ports.get_card(conn, org_id, row["card_id"], lock=True) if row["card_id"] else None
    # 사람 결정과 같은 카드 → 검토 순서로 잠근 뒤 처음 읽은 연결을 대조한다.
    locked = conn.execute(text("""
        SELECT * FROM agent_reviews WHERE org_id=:org AND id=:id FOR NO KEY UPDATE
    """), dict(org=org_id, id=row["id"])).mappings().one()
    if locked["card_id"] != row["card_id"]:
        raise ApiError(409, "INVALID_TRANSITION")
    row = locked
    # 재점검은 같은 검토를 유지하고, 가린 문구나 근거가 달라질 때만 새 판으로 올린다.
    changed_recheck = (item["source_kind"] == "photo" or
                       (item["source_kind"] == "daily_note" and draft.kind == "director_report"))
    changed_recheck = (changed_recheck and item["attempt"] > 1 and not card
                       and row["status"] in ("pending", "unassigned") and row["payload"] != payload)
    if changed_recheck or (card or row)["status"] == "rejected" or (row["status"] == "unassigned" and assignee and not card):
        review_audit.redraft(conn, req, row)
        row = conn.execute(text("""
            UPDATE agent_reviews SET status=:state,assignee_id=:assignee,payload=CAST(:payload AS jsonb),
                daily_note_id=:daily,consultation_note_id=:consultation,card_id=NULL,
                version=version+1,updated_at=clock_timestamp() WHERE org_id=:org_id AND id=:review RETURNING *
        """), dict(values, review=row["id"])).mappings().one()
    elif (row["daily_note_id"], row["consultation_note_id"]) != (draft.daily_note_id, draft.consultation_note_id):
        raise ApiError(409, "INVALID_TRANSITION")
    return item, req, row


def link(conn, org_id, row, card):
    if row["card_id"] == card["id"]:
        return
    if row["card_id"] or row["status"] not in ("pending", "unassigned") or card["status"] in ("rejected", "done", "approved"):
        raise ApiError(409, "INVALID_TRANSITION")
    conn.execute(text("""
        UPDATE agent_reviews SET card_id=:card,assignee_id=:owner,status=:status,updated_at=clock_timestamp()
        WHERE org_id=:org AND id=:id
    """), dict(org=org_id, id=row["id"], card=card["id"], owner=card["assignee_id"], status=card["status"]))


def hand_over_prep(conn, org_id, booking_id, teacher_id, payload):
    """상담 준비를 새 담임 것으로 바꾼다. 옛 담임 기준으로 쓴 요약과 달라진 것은 새 담임 것으로 덮는다."""
    conn.execute(text("""
        UPDATE agent_reviews SET assignee_id=:teacher,payload=CAST(:payload AS jsonb),version=version+1,updated_at=clock_timestamp()
        WHERE org_id=:org AND incident_id=:id AND purpose='consult_prep' AND assignee_id IS DISTINCT FROM :teacher
    """), dict(org=org_id, id=booking_id, teacher=teacher_id, payload=json.dumps(payload, ensure_ascii=False)))


def save_changes(conn, org_id, review_id, changes):
    """상담 준비 검토안에 그동안 달라진 것을 덧붙인다. 상태와 판 번호는 그대로 둔다."""
    conn.execute(text("""
        UPDATE agent_reviews SET payload=payload||jsonb_build_object('changes',CAST(:changes AS jsonb))
        WHERE org_id=:org AND id=:id
    """), dict(org=org_id, id=review_id, changes=json.dumps(changes, ensure_ascii=False)))


def save_review(conn: Connection, org_id: UUID, dispatch_id: UUID, draft: CardDraft,
                *, card_id: UUID | None = None) -> UUID:
    with conn.begin_nested():
        item, req, row = reserve(conn, org_id, dispatch_id, draft)
        if card_id:
            card = ports.get_card(conn, org_id, card_id, lock=True)
            if draft.kind == "daily_note":
                matches = card["subject_type"] == "daily_note_batch" and str(card["subject_id"]) == str(item["source_id"])
            else:
                matches = req and req["id"] == card["request_id"]
                matches = matches and (draft.kind == "director_report" or item["work_type"] == req["type"])
            if not matches or card["kind"] != public_kind(item, draft.kind):
                raise ApiError(404, "NOT_FOUND")
            link(conn, org_id, row, card)
        elif req and not row["card_id"] and (
            (draft.kind == "needs_info" and item["work_type"] == req["type"] == "consultation"
             and not store.is_ask(conn, org_id, dispatch_id))
            or (draft.kind == "director_report" and draft.purpose == "human" and row["assignee_id"])
        ):
            from app.modules.cards.commands import _create

            link(conn, org_id, row, _create(conn, org_id, item, req, row, draft))
        return row["id"]
