"""접수와 대화의 쓰기 명령. 호출자가 연 트랜잭션에서 이력·알림·배정을 함께 저장한다."""

import json
from hashlib import sha256
from uuid import UUID, uuid4

from app.core.pii_fields import pii_json, pii_text
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.consultations import slot_audit
from app.modules.orchestration import flow_audit
from app.api.schemas.actions import MessageIn
from app.api.schemas.requests import RequestCreateIn
from app.core import config, scope, users
from app.core.care import care_view, check_parent_change, input_detail, request_intent
from app.core.consents import require_complete
from app.core.constants import CARE_REQUEST_TYPES
from app.core.errors import ApiError
from app.core.request_id import active_trace_id
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident
from app.modules.orchestration.scope import build_scope
from app.modules.requests import audit
from app.modules.requests import care as care_service
from app.modules.requests.events import record, set_status
from app.modules.requests.ports import care, get_request, group_inquiries, messages

__all__ = ["care", "get_request", "group_inquiries", "messages", "create_request", "append_message",
           "save_classification", "update_care", "followup_allowed", "create_followup"]


def _user(org_id, user_id, *roles):
    user = users.get_member(user_id)
    if not user or not user.is_active or user.org_id != org_id or user.role not in roles:
        raise ApiError(403, "FORBIDDEN_ROLE")
    return user


def homeroom_teacher(conn, req, *, lock=False):
    if lock:
        # 교체를 기다린 뒤에는 새 문장에서 바뀐 user_id로 users를 다시 조인한다.
        conn.execute(text("""
            SELECT user_id FROM classroom_staff WHERE org_id=:org_id AND classroom_id=:classroom_id
            ORDER BY user_id FOR SHARE
        """), req).all()
    return conn.scalar(text("""
        SELECT s.user_id FROM classroom_staff s JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
        WHERE s.org_id=:org_id AND s.classroom_id=:classroom_id AND u.role='teacher' AND u.is_active
          AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
          AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)
        ORDER BY s.is_homeroom DESC,s.created_at,s.user_id LIMIT 1
    """), req)


def assigned_teacher(conn, req, *, lock=False):
    """마지막 원장 재배정의 활성 교사를 우선하고, 없으면 현재 담임을 고른다."""
    teacher = conn.scalar(text("""
        SELECT u.id FROM users u
        WHERE u.org_id=:org_id AND u.role='teacher' AND u.is_active AND u.id::text=(
            SELECT detail->>'to' FROM events
            WHERE org_id=:org_id AND request_id=:id AND action='reassigned'
            ORDER BY id DESC LIMIT 1)
        FOR SHARE
    """), req)
    return teacher if teacher else homeroom_teacher(conn, req, lock=lock)


def _enqueue(conn, req, message_id, trace_id, teacher_id):
    org = req["org_id"]
    parent = _user(org, req["requester_id"], "parent")
    target = build_scope(conn, org, parent, classroom_id=req["classroom_id"], child_id=req["child_id"],
                         request_id=req["id"], teacher=users.get_member(teacher_id) if teacher_id else None)
    store.enqueue(conn, org, Incident(org, req["id"], "request", req["id"], message_id, req["type"],
                                     target, trace_id or str(uuid4())))


def _insert_message(conn, req, sender_id, body):
    return dict(conn.execute(pii_text("""
        INSERT INTO request_messages (org_id,request_id,sender_type,sender_id,body)
        VALUES (:org,:id,'user',:user,:body) RETURNING id,sender_type,body,created_at
    """, reads=('request_messages.body',), writes={"body": 'request_messages.body'}), dict(org=req["org_id"], id=req["id"], user=sender_id, body=body)).mappings().one())


def append_scope_notice(conn: Connection, org_id: UUID, request_id: UUID, body: str) -> int:
    """감독이 접수 잠금과 H7 선점을 확인한 뒤 보류·원장 보고와 함께 안내를 저장한다."""
    return conn.execute(pii_text("""
        INSERT INTO request_messages (org_id,request_id,sender_type,body)
        VALUES (:org,:rid,'agent',:body) RETURNING id
    """, writes={"body": "request_messages.body"}), dict(org=org_id, rid=request_id, body=body)).scalar_one()


def intake(conn, user, *, client_request_id, type, body, child_id, trace_id, design, previous_request_id=None,
           pickup_guardian_id=None, source_note_id=None, **care_fields):
    from app.modules.daily_notes.notes import request_received

    values = {"org": user.org_id, "user": user.id, "key": client_request_id}
    existing = pii_json("SELECT * FROM requests WHERE requester_id=:user AND client_request_id=:key", reads=('requests.title', 'requests.body', 'requests.care_detail'))
    old = conn.execute(existing, values).mappings().one_or_none()
    if old is not None:
        scope.request_in_scope(user, old["id"], connection=conn)
        require_complete(user)
        return old, False
    child = scope.child_in_scope(user, child_id, connection=conn)
    if source_note_id is not None:
        note = scope.note_in_scope(user, source_note_id, connection=conn)
        scope._checked(user, note, note["child_id"] == child_id, "note", source_note_id)
    detail = input_detail(type, pickup_guardian_id=pickup_guardian_id, **care_fields)
    if type == "pickup" and pickup_guardian_id is not None:
        detail.update(care_service.validate_guardian(conn, user, child_id, pickup_guardian_id))
    if previous_request_id is not None:
        prev = scope.request_in_scope(user, previous_request_id, connection=conn)
        if prev["status"] not in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION")
    require_complete(user)
    missing = care_view([], type, detail)["missing_fields"] if type in CARE_REQUEST_TYPES else []
    row = conn.execute(pii_json("""
        INSERT INTO requests (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,title,
                              previous_request_id,missing_fields,care_detail,source_note_id,intent)
        VALUES (:org,:class,:child,:user,:key,:type,:body,:title,:previous,CAST(:missing AS jsonb),CAST(:care AS jsonb),:note,:intent)
        ON CONFLICT (requester_id,client_request_id) DO NOTHING RETURNING *
    """, reads=('requests.title', 'requests.body', 'requests.care_detail'), writes={"body": 'requests.body', "title": 'requests.title', "care": 'requests.care_detail'}), {**values, "class": child["classroom_id"], "child": child_id, "type": type, "body": body,
           "intent": request_intent(type, None), "title": body.split("\n")[0][:40], "previous": previous_request_id,
           "care": json.dumps(detail), "note": source_note_id, "missing": json.dumps(missing)}).mappings().one_or_none()
    if row is None:
        slot_audit.conflict("intake", "23505")
        old = conn.execute(existing, values).mappings().one()
        scope.request_in_scope(user, old["id"], connection=conn)
        return old, False
    req = dict(row)
    msg = _insert_message(conn, req, user.id, body)
    if type in CARE_REQUEST_TYPES or design == "a":
        req["assignee_id"] = homeroom_teacher(conn, req)
        assign(conn, user.org_id, req["id"], req["assignee_id"])
    event = record(conn, req, "created", actor_type="user", actor_id=user.id, to_status="received", trace_id=trace_id,
                   **({"fields": list(detail)} if type in CARE_REQUEST_TYPES else {}))
    if design == "a":
        _enqueue(conn, req, msg["id"], trace_id, req["assignee_id"])
    request_received(conn, req, event)
    return req, True


def create_request(conn: Connection, org_id: UUID, requester_id: UUID, data: dict) -> UUID:
    parent = _user(org_id, requester_id, "parent")
    req, _ = intake(conn, parent, **RequestCreateIn.model_validate(data).model_dump(), design=config.settings.agent_design,
                    source_note_id=data.get("source_note_id"), trace_id=data.get("trace_id") or active_trace_id.get())
    return req["id"]


def add_message(conn, req, user, body):
    if user.id != req["requester_id"] or user.org_id != req["org_id"] or user.role != "parent":
        raise ApiError(403, "FORBIDDEN_ROLE")
    if req["status"] in ("completed", "rejected"):
        raise ApiError(409, "INVALID_TRANSITION")
    msg = _insert_message(conn, req, user.id, body)
    is_a = store.started_design(conn, "request", req["id"]) == "a"
    conn.execute(text("""
        UPDATE requests SET updated_at=clock_timestamp(),
          parent_confirmed_at=CASE WHEN :reset THEN NULL ELSE parent_confirmed_at END
        WHERE org_id=:org AND id=:id
    """), dict(org=user.org_id, id=req["id"], reset=is_a))
    if is_a:
        teacher = assigned_teacher(conn, req)
        req["assignee_id"] = teacher
        assign(conn, user.org_id, req["id"], teacher)
        _enqueue(conn, req, msg["id"], active_trace_id.get(), teacher)
    return msg | {"sender_role": user.role}, is_a


def append_message(conn: Connection, org_id: UUID, request_id: UUID, sender_id: UUID, body: str) -> int:
    """보호자 글은 새 입력 판, 사람 승인 직후의 회신은 배정 없는 대화 행으로 남긴다."""
    req = get_request(conn, org_id, request_id, lock=True)
    if sender_id == req["requester_id"]:
        from app.modules.requests.requests import parent_message
        parent = _user(org_id, sender_id, "parent")
        msg, _ = parent_message(conn, parent, request_id, MessageIn(body=body).body)
        return msg["id"]
    if req["status"] != "approved":
        raise ApiError(409, "INVALID_TRANSITION")
    staff = _user(org_id, sender_id, "teacher", "director")
    scope.request_in_scope(staff, request_id, connection=conn)
    return _insert_message(conn, req, sender_id, body)["id"]


def assign(conn, org_id, request_id, assignee_id):
    conn.execute(text("UPDATE requests SET assignee_id=:teacher WHERE org_id=:org AND id=:id RETURNING id"),
                 dict(org=org_id, id=request_id, teacher=assignee_id)).scalar_one()


def reclassify_risk(conn, org_id, request_id, risk_level, risk_category):
    conn.execute(text("""
        UPDATE requests SET risk_level=:risk,risk_category=:category,risk_reason=NULL WHERE org_id=:org AND id=:id RETURNING id
    """), dict(org=org_id, id=request_id, risk=risk_level, category=risk_category)).scalar_one()


def save_fields(conn, org_id, request_id, fields):
    req = get_request(conn, org_id, request_id, lock=True)
    if req["status"] in ("completed", "rejected"):
        raise ApiError(409, "INVALID_TRANSITION")
    values = {k: fields.get(k, req[k]) for k in ("topic_key", "urgency", "risk_level", "risk_category", "intent")}
    values["risk_reason"] = audit.reason(fields) if "risk_level" in fields else req["risk_reason"]
    conn.execute(text("""
        UPDATE requests SET topic_key=:topic_key,urgency=:urgency,risk_level=:risk_level,
          risk_category=:risk_category,intent=:intent,risk_reason=CAST(:reason AS jsonb) WHERE org_id=:org AND id=:id
    """), dict(values, org=org_id, id=request_id, reason=values["risk_reason"] and json.dumps(values["risk_reason"])))
    return req | values


def save_classification(conn: Connection, org_id: UUID, request_id: UUID, fields: dict) -> None:
    req = save_fields(conn, org_id, request_id, fields)
    actor = dict(actor_type="agent", agent_name="supervisor",
                 **audit.classification(fields), **flow_audit.classification(fields, {"risk_level": fields.get("proposed_risk_level")}))
    if req["type"] in CARE_REQUEST_TYPES or req["status"] in ("on_hold", "escalated", "sent_or_booked"):
        record(conn, req, "classified", **actor)
        return
    notice = req["type"] == "inquiry" and req["intent"] == "notice"
    set_status(conn, req, "awaiting_review" if notice else "classified", action="classified", **actor)


def update_care(conn: Connection, org_id: UUID, request_id: UUID, version: int, changes: dict) -> None:
    """기존 수정·인용 검사 후 완성한 care_detail을 받는다. 판 변경 이력은 해당 버튼에서 남긴다."""
    req = get_request(conn, org_id, request_id, lock=True)
    if type(version) is not int or version < 1:
        raise ApiError(422, "VALIDATION_FAILED", field="version")
    check_parent_change(req["type"], req["status"], care_service.view(conn, req), version)
    detail = changes["care_detail"]
    missing = care_view([], req["type"], detail)["missing_fields"]
    conn.execute(pii_json("""
        UPDATE requests SET care_detail=CAST(:care AS jsonb),missing_fields=CAST(:missing AS jsonb)
        WHERE id=:id AND org_id=:org
    """, writes={"care": 'requests.care_detail'}), dict(id=request_id, org=org_id, care=json.dumps(detail), missing=json.dumps(missing)))


def unlink_notes(conn, org_id, note_ids):
    return conn.execute(text("""
        UPDATE requests SET source_note_id=NULL WHERE org_id=:org AND source_note_id=ANY(CAST(:notes AS uuid[]))
    """), dict(org=org_id, notes=note_ids)).rowcount


def reset_confirmation(conn, req):
    conn.execute(text("UPDATE requests SET parent_confirmed_at=NULL WHERE org_id=:org_id AND id=:id"), req)
    req["parent_confirmed_at"] = None


def slots_chosen(conn, req, card, actor_id):
    set_status(conn, req, "awaiting_review", action="checked", card=card, actor_type="user", actor_id=actor_id)


def resume(conn, req, *, card, **actor):
    status = "awaiting_review"
    if card["kind"] == "consult_slots" and store.started_design(conn, "request", req["id"]) == "a":
        from app.modules.consultations.commands import has_choice

        if not has_choice(conn, req["org_id"], card["id"]):
            status = "needs_info"
    set_status(conn, req, status, action="resumed", card=card, **actor)


def slot_hold_expired(conn, req, card):
    set_status(conn, req, "needs_info", action="slot_hold_expired", card=card)


def confirm(conn, req, user):
    if req["type"] != "complaint" or req["status"] != "sent_or_booked":
        raise ApiError(409, "INVALID_TRANSITION")
    if req["parent_confirmed_at"] is None:
        req.update(conn.execute(pii_json("""
            UPDATE requests SET parent_confirmed_at=clock_timestamp(),updated_at=clock_timestamp()
            WHERE org_id=:org_id AND id=:id RETURNING *
        """, reads=('requests.title', 'requests.body', 'requests.care_detail')), req).mappings().one())
        record(conn, req, "parent_confirmed", actor_type="user", actor_id=user.id)


def followup_allowed(request_type, work_type):
    return request_type is not None and work_type in ("inquiry", "consultation") and work_type != request_type


def followup_body(dialogue, item):
    # 감독 입력은 메시지 ID 순으로 원문을 줄바꿈 하나로 잇는다. 교사의 답을 보호자 글로 옮기지 않는다.
    start, end = item["evidence_start"], item["evidence_end"]
    if start is None:
        return dialogue[-1]["body"]
    offset = 0
    for msg in dialogue:
        stop = offset + len(msg["body"])
        if msg["sender_role"] == "parent" and offset <= start < end <= stop:
            body = msg["body"][start-offset:end-offset]
            if body.strip():
                return body
        offset = stop + 1
    raise ApiError(409, "INVALID_TRANSITION")


def create_followup(conn: Connection, org_id: UUID, dispatch_id: UUID, confirmed_by: UUID) -> UUID:
    teacher = _user(org_id, confirmed_by, "teacher")
    item = store.get_dispatch(conn, org_id, dispatch_id)
    if item["source_kind"] != "request" or item["seq"] is None:
        raise ApiError(409, "INVALID_TRANSITION")
    req = get_request(conn, org_id, UUID(item["source_id"]), lock=True)
    item = store.get_dispatch(conn, org_id, dispatch_id, lock=True)
    if (not followup_allowed(req["type"], item["work_type"])
            or (req["child_id"], req["classroom_id"]) != (item["child_id"], item["classroom_id"])):
        raise ApiError(409, "INVALID_TRANSITION")
    parent = _user(org_id, req["requester_id"], "parent")
    build_scope(conn, org_id, parent, classroom_id=req["classroom_id"], child_id=req["child_id"],
                teacher=teacher, request_id=req["id"])
    if item["followup_request_id"]:
        return item["followup_request_id"]
    dialogue = messages(conn, org_id, req["id"])
    # 교사 회신은 입력 판을 올리지 않는다. 접수 뒤 추가된 회신은 근거 범위에서도 제외한다.
    while dialogue and dialogue[-1]["sender_role"] != "parent":
        dialogue.pop()
    if not dialogue or dialogue[-1]["id"] != item["input_version"]:
        raise ApiError(409, "INVALID_TRANSITION")
    body = followup_body(dialogue, item)
    # API 제출 키는 최대 64자다. 전용 키는 그보다 길어 보호자가 먼저 차지할 수 없다.
    key = f"{req['id']}:{item['input_version']}:{item['seq']}"
    linked, _ = intake(conn, parent, type=item["work_type"], body=body, child_id=req["child_id"],
                       client_request_id="followup:" + sha256(key.encode()).hexdigest(), design="a",
                       trace_id=item["trace_id"])
    store.link_followup(conn, org_id, dispatch_id, linked["id"])
    record(conn, linked, "assigned", actor_type="user", actor_id=confirmed_by, dispatch_id=str(dispatch_id))
    return linked["id"]
