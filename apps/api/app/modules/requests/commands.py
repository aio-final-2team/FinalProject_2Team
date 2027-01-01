"""접수와 대화의 쓰기 명령. 호출자가 연 트랜잭션에서 이력·알림·배정을 함께 저장한다."""

import json
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.schedule import KST
from app.modules.consultations import slot_audit
from app.modules.orchestration import flow_audit
from app.api.schemas.actions import MessageIn
from app.api.schemas.requests import RequestCreateIn
from app.core import config, scope, users
from app.core.care import care_view, check_parent_change, edited_title, input_detail, request_intent, sort_minute
from app.core.consents import require_complete
from app.core.constants import CARE_REQUEST_TYPES
from app.core.errors import ApiError
from app.core.request_id import active_trace_id
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident
from app.modules.orchestration.scope import build_scope
from app.modules.requests import audit, supervisor
from app.modules.requests import care as care_service
from app.modules.requests.events import record, set_status
from app.modules.requests.ports import care, get_request, group_inquiries, messages

__all__ = ["care", "get_request", "group_inquiries", "messages", "create_request", "append_message",
           "save_classification", "update_care", "followup_allowed", "create_followup"]


def _user(conn, org_id, user_id, *roles):
    user = users.get_user(user_id, conn)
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
    parent = _user(conn, org, req["requester_id"], "parent")
    target = build_scope(conn, org, parent, classroom_id=req["classroom_id"], child_id=req["child_id"],
                         request_id=req["id"], teacher=users.get_user(teacher_id, conn) if teacher_id else None)
    store.enqueue(conn, org, Incident(org, req["id"], "request", req["id"], message_id, req["type"],
                                     target, trace_id or str(uuid4())))


def _insert_message(conn, req, sender_id, body, sent_at=None):
    return dict(conn.execute(text("""
        INSERT INTO request_messages (org_id,request_id,sender_type,sender_id,body,created_at)
        VALUES (:org,:id,'user',:user,:body,COALESCE(:sent,now())) RETURNING id,sender_type,body,created_at
    """), dict(org=req["org_id"], id=req["id"], user=sender_id, body=body, sent=sent_at)).mappings().one())


def append_scope_notice(conn: Connection, org_id: UUID, request_id: UUID, body: str) -> int:
    """감독이 접수 잠금과 H7 선점을 확인한 뒤 보류·원장 보고와 함께 안내를 저장한다."""
    return conn.execute(text("""
        INSERT INTO request_messages (org_id,request_id,sender_type,body)
        VALUES (:org,:rid,'agent',:body) RETURNING id
    """), dict(org=org_id, rid=request_id, body=body)).scalar_one()


CARE_DATE_DAYS = 31  # 화면·AI가 정할 수 있는 날: 보낸 날부터 31일 뒤까지


def sent_date(conn):
    return conn.scalar(text("SELECT (now() AT TIME ZONE 'Asia/Seoul')::date"))


def valid_care_date(value, sent):
    """보낸 날~31일 뒤 안의 날짜만 받아요. 밖이면 None."""
    return value if value is not None and 0 <= (value - sent).days <= CARE_DATE_DAYS else None


def intake(conn, user, *, client_request_id, type, body, child_id, trace_id, design, previous_request_id=None,
           pickup_guardian_id=None, source_note_id=None, consult_mode=None, care_date=None, same_day=None, sent_at=None,
           care_dates=(), medications=(), med_index=None, days_from=None, quiet=False, date_unclear=False, **care_fields):
    """care_dates는 여러 날, medications는 약이 둘 이상인 부탁이에요. 날마다 약마다 요청 하나예요.
    첫날의 첫 약 요청을 돌려주고, 나머지는 days_from에 첫 요청을, med_index에 몇 번째 약인지를 적어 하나씩 더 만들어요."""
    from app.modules.daily_notes.notes import request_received

    care_date, *more_days = sorted(set(care_dates)) or [care_date]
    if len(medications) > 1:
        med_index = 0
    if medications:
        care_fields |= medications[0]
    values = {"org": user.org_id, "user": user.id, "key": client_request_id}
    existing = text("SELECT * FROM requests WHERE requester_id=:user AND client_request_id=:key")
    old = conn.execute(existing, values).mappings().one_or_none()
    if old is not None:
        scope.request_in_scope(user, old["id"], connection=conn)
        require_complete(user, conn)
        return old, False
    child = scope.child_in_scope(user, child_id, connection=conn)
    if source_note_id is not None:
        note = scope.note_in_scope(user, source_note_id, connection=conn)
        scope._checked(user, note, note["child_id"] == child_id, "note", source_note_id)
    detail = input_detail(type, pickup_guardian_id=pickup_guardian_id, **care_fields)
    if type == "pickup" and pickup_guardian_id is not None:
        from app.core.pickup_notice import registered_detail
        detail = registered_detail(detail, care_service.validate_guardian(conn, user, child_id, pickup_guardian_id))
    if previous_request_id is not None:
        prev = scope.request_in_scope(user, previous_request_id, connection=conn)
        if prev["status"] not in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION")
    require_complete(user, conn)
    missing = care_view([], type, detail)["missing_fields"] if type in CARE_REQUEST_TYPES else []
    day = None
    if type in CARE_REQUEST_TYPES:
        # 화면이 고른 날이 먼저예요. 없으면 보낸 날에 두고, 글에 다른 날이 있으면 AI가 읽어 옮겨요(care_read).
        # sent_at: 다른 글에서 나눠 만든 요청은 보호자가 그 글을 보낸 때가 기준이에요.
        today = sent_at.astimezone(KST).date() if sent_at else sent_date(conn)
        # same_day: 형제 칸처럼 원래 요청의 할 날을 그대로 옮길 때. 자정이 지나 만들어도 날이 밀리지 않아요.
        day = same_day or valid_care_date(care_date, today)
        if care_date is not None and day is None:
            raise ApiError(422, "VALIDATION_FAILED", field="care_date")
        detail["care_date_source"] = "screen" if day is not None else None
        day = day or (None if date_unclear else today)
        if date_unclear:
            detail.update(split_date_unclear=True, care_checks=["date"])
        if days_from is not None:
            detail["days_from"] = str(days_from)
        if med_index is not None:
            detail |= {"med_index": med_index, "care_checks": ["one_of_meds"]}  # 글에는 다른 약도 적혀 있어 두 번 먹이지 않게 알려요
    row = conn.execute(text("""
        INSERT INTO requests (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,title,
                              previous_request_id,missing_fields,care_detail,source_note_id,intent,consult_mode,care_date,created_at)
        VALUES (:org,:class,:child,:user,:key,:type,:body,:title,:previous,CAST(:missing AS jsonb),CAST(:care AS jsonb),:note,:intent,:consult_mode,:day,COALESCE(:sent,now()))
        ON CONFLICT (requester_id,client_request_id) DO NOTHING RETURNING *
    """), {**values, "class": child["classroom_id"], "child": child_id, "type": type, "body": body,
           "intent": request_intent(type, None), "title": (body.split("\n")[0] if med_index is None else edited_title(type, detail, body.split("\n")[0]))[:40], "previous": previous_request_id,
           "care": json.dumps(detail), "note": source_note_id, "missing": json.dumps(missing),
           "consult_mode": consult_mode, "day": day, "sent": sent_at}).mappings().one_or_none()
    if row is None:
        slot_audit.conflict("intake", "23505")
        old = conn.execute(existing, values).mappings().one()
        scope.request_in_scope(user, old["id"], connection=conn)
        return old, False
    req = dict(row)
    msg = _insert_message(conn, req, user.id, body, sent_at)
    if type in CARE_REQUEST_TYPES or design == "a":
        req["assignee_id"] = homeroom_teacher(conn, req)
        assign(conn, user.org_id, req["id"], req["assignee_id"])
    event = record(conn, req, "created", actor_type="user", actor_id=user.id, to_status="received", trace_id=trace_id,
                   **({"fields": [k for k in detail if k not in ("care_date_source", "days_from", "med_index", "care_checks")]} if type in CARE_REQUEST_TYPES else {}),
                   **({"copied": True} if quiet or days_from is not None else {}))
    if design == "a":
        _enqueue(conn, req, msg["id"], trace_id, req["assignee_id"])
    request_received(conn, req, event)
    for index, med, other in [(med_index, {}, other) for other in more_days] + [
            (index, med, other) for index, med in enumerate(medications) if index for other in (care_date, *more_days)]:
        key = "day:" + sha256(f"{req['id']}:{other}{f':{index}' if index else ''}".encode()).hexdigest()
        intake(conn, user, client_request_id=key, type=type, body=body, child_id=child_id, trace_id=trace_id, design=design,
               pickup_guardian_id=pickup_guardian_id, care_date=other, days_from=req["id"], med_index=index, **{**care_fields, **med})
    return req, True


def day_group(conn, req):
    """여러 날이나 여러 약으로 함께 접수한 요청들이에요(이 요청 포함, 할 날 순서)."""
    return [dict(row) for row in conn.execute(text("""
        SELECT * FROM requests WHERE org_id=:org AND requester_id=:user AND (id::text=:first OR care_detail->>'days_from'=:first)
        ORDER BY care_date,id
    """), dict(org=req["org_id"], user=req["requester_id"], first=req["care_detail"].get("days_from") or str(req["id"]))).mappings()]


def other_days(conn, req):
    """첫날 요청의 첫 글이면 함께 접수한 열린 다른 날이에요. 나중에 하루에만 덧붙인 글은 다른 날의 글이 아니라서 비어요."""
    if req["care_detail"].get("days_from") or conn.scalar(text("""
            SELECT count(*) FROM request_messages WHERE org_id=:org_id AND request_id=:id AND sender_id=:requester_id"""), req) != 1:
        return []
    return [row for row in day_group(conn, req) if row["id"] != req["id"] and row["status"] in ("received", "assigned")]


def copied_input(conn, req, message_id):
    """다른 요청의 글을 그대로 옮긴 입력인지 봐요. "day"는 여러 날 복사, "sibling"은 형제 복사예요.
    글에 섞인 질문은 원래 요청이 한 번만 접수하고, 급한 말도 여러 날 복사에서는 되풀이해 보고하지 않아요."""
    if req["type"] not in CARE_REQUEST_TYPES:
        return None
    first = conn.scalar(text("SELECT min(id) FROM request_messages WHERE org_id=:org_id AND request_id=:id"), req) == message_id
    if first:
        return "day" if req["care_detail"].get("days_from") else "sibling" if req["care_detail"].get("copied_from") else None
    return "day" if conn.scalar(text("""SELECT EXISTS (SELECT FROM events WHERE org_id=:org AND request_id=:id AND action='message_added'
        AND detail->>'copied'='true' AND detail->>'message_id'=:mid)"""), dict(org=req["org_id"], id=req["id"], mid=str(message_id))) else None


def create_request(conn: Connection, org_id: UUID, requester_id: UUID, data: dict) -> UUID:
    parent = _user(conn, org_id, requester_id, "parent")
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


def append_message(conn: Connection, org_id: UUID, request_id: UUID, sender_id: UUID, body: str, *, beside: bool = False) -> int:
    """보호자 글은 새 입력 판, 사람 승인 직후의 회신은 배정 없는 대화 행으로 남긴다."""
    req = get_request(conn, org_id, request_id, lock=True)
    if sender_id == req["requester_id"]:
        from app.modules.requests.requests import parent_message
        parent = _user(conn, org_id, sender_id, "parent")
        msg, _ = parent_message(conn, parent, request_id, MessageIn(body=body).body)
        return msg["id"]
    # beside: 확정한 상담에 이어 쓴 글이라 요청 상태를 그대로 둔 채 답한다.
    if req["status"] != "approved" and not beside:
        raise ApiError(409, "INVALID_TRANSITION")
    staff = _user(conn, org_id, sender_id, "teacher", "director")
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
    values["risk_reason"] = audit.stored_reason(fields) if "risk_level" in fields else req["risk_reason"]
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


def set_care_date(conn, org_id, request_id, day):
    conn.execute(text("UPDATE requests SET care_date=:day WHERE id=:id AND org_id=:org"),
                 dict(id=request_id, org=org_id, day=day))


def update_care(conn: Connection, org_id: UUID, request_id: UUID, version: int, changes: dict) -> None:
    """기존 수정·인용 검사 후 완성한 care_detail을 받는다. 보호자가 칸을 고쳤으면 title도 받는다. 판 변경 이력은 해당 버튼에서 남긴다."""
    req = get_request(conn, org_id, request_id, lock=True)
    if type(version) is not int or version < 1:
        raise ApiError(422, "VALIDATION_FAILED", field="version")
    check_parent_change(req["type"], req["status"], care_service.view(conn, req), version)
    detail = changes["care_detail"]
    missing = care_view([], req["type"], detail)["missing_fields"]
    conn.execute(text("""
        UPDATE requests SET care_detail=CAST(:care AS jsonb),missing_fields=CAST(:missing AS jsonb),title=COALESCE(:title,title)
        WHERE id=:id AND org_id=:org
    """), dict(id=request_id, org=org_id, care=json.dumps(detail), missing=json.dumps(missing), title=changes.get("title")))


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
        req.update(conn.execute(text("""
            UPDATE requests SET parent_confirmed_at=clock_timestamp(),updated_at=clock_timestamp()
            WHERE org_id=:org_id AND id=:id RETURNING *
        """), req).mappings().one())
        record(conn, req, "parent_confirmed", actor_type="user", actor_id=user.id)


def followup_allowed(request_type, work_type, ask=False):
    """ask는 담임이 이어 가야 하는 부탁이다(store.ASK). 상담 접수의 둘째 상담도 든다."""
    return request_type is not None and work_type in ("inquiry", "consultation") and (work_type != request_type or ask)


def followup_body(dialogue, item):
    # 감독 입력은 메시지 ID 순으로 원문을 줄바꿈 하나로 잇는다. 교사의 답을 보호자 글로 옮기지 않는다.
    # 상담 부탁과 희망 시간처럼 한 업무가 여러 글에 걸치면 보호자 글 조각만 잇는다.
    start, end = item["evidence_start"], item["evidence_end"]
    if start is None:
        return dialogue[-1]["body"]
    # 조각만 옮기면 "그날"이 언제인지 잃는다. 그 말이 가리키는 보호자의 앞말을 괄호로 같이 옮긴다.
    flags = item.get("flags") or {}
    ranges, leans = flags.get("consultation_spans") or [(start, end)], flags.get("leans_on") or ()
    whole = "\n".join(msg["body"] for msg in dialogue)
    offset, parts = 0, []
    for msg in dialogue:
        for start, end in ranges:
            left, right = max(start, offset), min(end, offset + len(msg["body"]))
            body = supervisor.with_leans(whole, left, right, leans) if left < right else ""
            if msg["sender_role"] == "parent" and body.strip():
                parts.append(body)
        offset += len(msg["body"]) + 1
    if parts:
        return "\n".join(parts)
    raise ApiError(409, "INVALID_TRANSITION")


def create_followup(conn: Connection, org_id: UUID, dispatch_id: UUID, confirmed_by: UUID) -> UUID:
    teacher = _user(conn, org_id, confirmed_by, "teacher")
    item = store.get_dispatch(conn, org_id, dispatch_id)
    if item["source_kind"] != "request" or item["seq"] is None:
        raise ApiError(409, "INVALID_TRANSITION")
    req = get_request(conn, org_id, UUID(item["source_id"]), lock=True)
    item = store.get_dispatch(conn, org_id, dispatch_id, lock=True)
    ask = store.is_ask(conn, org_id, dispatch_id, still_open=True)
    if (store.is_ask(conn, org_id, dispatch_id) and not ask
            or not followup_allowed(req["type"], item["work_type"], ask)
            or (req["child_id"], req["classroom_id"]) != (item["child_id"], item["classroom_id"])):
        raise ApiError(409, "INVALID_TRANSITION")
    parent = _user(conn, org_id, req["requester_id"], "parent")
    build_scope(conn, org_id, parent, classroom_id=req["classroom_id"], child_id=req["child_id"],
                teacher=teacher, request_id=req["id"])
    if item["followup_request_id"]:
        return item["followup_request_id"]
    dialogue = messages(conn, org_id, req["id"])
    # 교사 회신은 입력 판을 올리지 않는다. 접수 뒤 추가된 회신은 근거 범위에서도 제외한다.
    # 열린 부탁은 새 글이 이어 받지 않는다. 그 부탁이 있던 글까지만 본다. 거두거나 바꿔 닫힌 부탁은 위에서 409로 막는다.
    while dialogue and (dialogue[-1]["sender_role"] != "parent" or ask and dialogue[-1]["id"] > item["input_version"]):
        dialogue.pop()
    if not dialogue or dialogue[-1]["id"] != item["input_version"]:
        raise ApiError(409, "INVALID_TRANSITION")
    item["flags"] = conn.scalar(text("""SELECT detail->'flags' FROM events WHERE org_id=:org AND request_id=:rid
        AND action='assigned' AND detail->>'dispatch_id'=:key AND detail ? 'flags' ORDER BY id DESC LIMIT 1"""),
        dict(org=org_id, rid=req["id"], key=str(dispatch_id)))
    body = followup_body(dialogue, item)
    # API 제출 키는 최대 64자다. 전용 키는 그보다 길어 보호자가 먼저 차지할 수 없다.
    key = f"{req['id']}:{item['input_version']}:{item['seq']}"
    linked, _ = intake(conn, parent, type=item["work_type"], body=body, child_id=req["child_id"],
                       client_request_id="followup:" + sha256(key.encode()).hexdigest(), design="a",
                       trace_id=item["trace_id"], sent_at=dialogue[-1]["created_at"])
    store.link_followup(conn, org_id, dispatch_id, linked["id"])
    record(conn, linked, "assigned", actor_type="user", actor_id=confirmed_by, dispatch_id=str(dispatch_id))
    return linked["id"]


def _quoted_time(dialogue, item):
    """나눈 AI가 귀가 글에서 인용한 시각이 "오후 4시"처럼 또렷할 때만 시간 칸(HH:MM)에 옮겨요. "4시"나 두 시각이면 비워 둬요."""
    if item["work_type"] != "pickup" or item["evidence_start"] is None:
        return {}
    piece = "\n".join(msg["body"] for msg in dialogue)[item["evidence_start"]:item["evidence_end"]]
    times = {sort_minute(piece[a:b]) for a, b in (item.get("flags") or {}).get("care_spans") or ()} - {None}
    return {"pickup_time": "{:02d}:{:02d}".format(*divmod(times.pop(), 60))} if len(times) == 1 else {}


def create_care_split(conn: Connection, org_id: UUID, item: dict) -> UUID | None:
    """함께 적힌 투약·귀가와, 케어 글에 섞인 질문을 보호자의 별도 요청으로 만든다.

    문의 답장 카드의 '검토 확인'과 상관없이 오늘 케어에 남는다. 빈 칸·할 날은 새 요청의 돌봄 읽기가 채운다.
    같은 글의 같은 항목은 한 번만 만든다(재시도해도 같은 제출 키)."""
    if item["source_kind"] != "request" or item["seq"] is None:
        return None
    req = get_request(conn, org_id, UUID(item["source_id"]), lock=True)
    if (item["work_type"] not in CARE_REQUEST_TYPES
            and not (req["type"] in CARE_REQUEST_TYPES and item["work_type"] in ("inquiry", "complaint", "consultation"))
            or (item.get("flags") or {}).get("intent") == "notice"):
        return None
    if req["type"] == item["work_type"] or (req["child_id"], req["classroom_id"]) != (item["child_id"], item["classroom_id"]):
        return None
    if req["status"] == "rejected" and conn.scalar(text(
            "SELECT EXISTS (SELECT FROM events WHERE org_id=:org_id AND request_id=:id AND action='cancelled')"), req):
        return None  # 나누는 사이에 보호자가 취소했어요. 선생님이 돌려보낸 요청에 섞인 질문은 그대로 접수해요
    parent = _user(conn, org_id, req["requester_id"], "parent")
    dialogue = messages(conn, org_id, req["id"])
    while dialogue and dialogue[-1]["sender_role"] != "parent":
        dialogue.pop()
    if not dialogue or dialogue[-1]["id"] != item["input_version"]:
        return None  # 그새 보호자 글이 더 왔으면 새 판이 다시 나눈다
    key = f"{req['id']}:{item['input_version']}:{item['seq']}"
    linked, created = intake(conn, parent, type=item["work_type"], body=followup_body(dialogue, item),
                             child_id=req["child_id"], client_request_id="care-split:" + sha256(key.encode()).hexdigest(),
                             design=config.settings.agent_design, trace_id=item["trace_id"],
                             sent_at=dialogue[-1]["created_at"],
                             date_unclear=item["work_type"] in CARE_REQUEST_TYPES,
                             **_quoted_time(dialogue, item))
    if created:
        if item["work_type"] in CARE_REQUEST_TYPES:
            # 나눈 글을 아직 읽지 않았어요. 앞 문장의 날을 leans_on이 빠뜨려도 AI가 원문과 함께 다시 봐요.
            # 보호자가 날을 골랐거나 앞 문장에 날이 있던 글이면, AI가 '날 말 없음'이라고 해도 오늘로 정하지 않고 물어봐요.
            detail = {**linked["care_detail"], "date_read_pending": True,
                      "date_named_before": bool(
                          req["care_detail"].get("care_date_source")
                          or "date" in req["care_detail"].get("care_checks", ())
                          or req.get("care_date") and req["care_date"] != req["created_at"].astimezone(KST).date()
                          or (item.get("flags") or {}).get("leans_on")),
                      "date_context": "\n".join(m["body"] for m in dialogue)}
            conn.execute(text("UPDATE requests SET care_detail=CAST(:care AS jsonb) WHERE id=:id"),
                         {"id": linked["id"], "care": json.dumps(detail)})
        record(conn, req, "checked", dispatch_id=str(item["id"]), care_split_request_id=str(linked["id"]))
    return linked["id"]

