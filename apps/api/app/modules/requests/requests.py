"""학부모 요청·대화·확인. 범위 검사와 SQL 변경을 같은 트랜잭션에서 해요."""

import json

from sqlalchemy import text

from app.api.labels import parent_label, staff_label
from app.core import scope
from app.core.constants import CARE_REQUEST_TYPES, MEDICATION_FIELDS
from app.core.care import input_detail, request_intent
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.consents import require_complete
from app.modules.requests.events import record, set_status
from app.core.jobs import dispatch
from app.modules.requests import care


def _lock(connection, request_id):
    return dict(connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                   {"id": request_id}).mappings().one())


def create(user, *, background_tasks, client_request_id, type, body, child_id, previous_request_id, trace_id, pickup_guardian_id=None, source_note_id=None, **care_fields):
    with transaction() as connection:
        values = {"org": user.org_id, "user": user.id, "key": client_request_id}
        old = connection.execute(text("SELECT * FROM requests WHERE requester_id=:user AND client_request_id=:key"),
                                 values).mappings().one_or_none()
        if old is not None:
            scope.request_in_scope(user, old["id"], connection=connection)
            require_complete(user)
            return old, False
        child = scope.child_in_scope(user, child_id, connection=connection)
        if source_note_id is not None:
            note = scope.note_in_scope(user, source_note_id, connection=connection)
            scope._checked(user, note, note["child_id"] == child_id, "note", source_note_id)
        detail = input_detail(type, pickup_guardian_id=pickup_guardian_id, **care_fields)
        if type == "pickup" and pickup_guardian_id is not None:
            detail.update(care.validate_guardian(connection, user, child_id, pickup_guardian_id))
        if previous_request_id is not None:
            prev = scope.request_in_scope(user, previous_request_id, connection=connection)
            if prev["status"] not in ("completed", "rejected"):
                raise ApiError(409, "INVALID_TRANSITION")
        require_complete(user)
        row = connection.execute(text("""
            INSERT INTO requests (org_id,classroom_id,child_id,requester_id,client_request_id,type,body,title,previous_request_id,missing_fields,care_detail,source_note_id,intent)
            VALUES (:org,:class,:child,:user,:key,:type,:body,:title,:previous,CAST(:missing AS jsonb),CAST(:care AS jsonb),:note,:intent)
            ON CONFLICT (requester_id,client_request_id) DO NOTHING RETURNING *
        """), {**values, "class": child["classroom_id"], "child": child_id, "type": type, "body": body,
               "intent": request_intent(type, None),  # 투약·귀가는 감독 AI를 거치지 않아요. 나머지는 분류 때 저장해요
               "title": body.split("\n")[0][:40], "previous": previous_request_id, "care": json.dumps(detail), "note": source_note_id,
               "missing": json.dumps([k for k in MEDICATION_FIELDS if not (detail.get(k) or "").strip()]
                                     if type == "medication" else [])}).mappings().one_or_none()
        if row is None:
            old = connection.execute(text("SELECT * FROM requests WHERE requester_id=:user AND client_request_id=:key"),
                                     values).mappings().one()
            scope.request_in_scope(user, old["id"], connection=connection)
            return old, False
        req = dict(row)
        connection.execute(text("""
            INSERT INTO request_messages (org_id,request_id,sender_type,sender_id,body)
            VALUES (:org,:request,'user',:user,:body)
        """), {**values, "request": req["id"], "body": body})
        if type in CARE_REQUEST_TYPES:
            teacher = connection.scalar(text("""
                SELECT s.user_id FROM classroom_staff s JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
                WHERE s.org_id=:org AND s.classroom_id=:class AND u.role='teacher' AND u.is_active
                  AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                  AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)
                ORDER BY s.is_homeroom DESC,s.created_at,s.user_id LIMIT 1
            """), {"org": user.org_id, "class": child["classroom_id"]})
            req["assignee_id"] = teacher
            connection.execute(text("UPDATE requests SET assignee_id=:teacher WHERE id=:id"),
                               {"id": req["id"], "teacher": teacher})
        event = record(connection, req, "created", actor_type="user", actor_id=user.id, to_status="received", trace_id=trace_id,
               **({"fields": list(detail)} if type in CARE_REQUEST_TYPES else {}))
        from app.modules.daily_notes.notes import request_received
        request_received(connection, req, event)
    if type not in CARE_REQUEST_TYPES:
        dispatch("request", req["id"], background_tasks)
    else:
        from app.modules.requests import care_read
        if care_read.empty_fields(type, detail):  # 글로만 적은 요청은 AI가 읽어 빈 칸을 채워요(응답은 기다리지 않아요)
            background_tasks.add_task(care_read.read_care, req["id"])
    return req, True


# 보류가 끝났거나 학부모가 고른 상담 후보가 24시간 넘게 확정되지 않은 카드. 목록은 이 조건으로 한 번에 골라요.
EXPIRE_DUE = """((c.status='on_hold' AND c.hold_until<=CURRENT_DATE) OR EXISTS (
            SELECT 1 FROM consultation_slots s WHERE s.card_id=c.id AND s.status='chosen_by_parent'
              AND s.chosen_at<=now()-interval '24 hours'
              AND EXISTS (SELECT 1 FROM requests r WHERE r.id=c.request_id AND r.status='awaiting_review')))"""


def _expire_due(connection, org_id, request_ids):
    if not request_ids:
        return set()
    return set(connection.scalars(text(f"""
        SELECT DISTINCT c.request_id FROM cards c
        WHERE c.org_id=:org AND c.request_id=ANY(CAST(:ids AS uuid[])) AND {EXPIRE_DUE}
    """), {"org": org_id, "ids": [str(i) for i in request_ids]}))


def _expire(connection, req):
    expired = connection.scalar(text(f"""
        SELECT EXISTS (SELECT 1 FROM cards c WHERE c.request_id=:id AND {EXPIRE_DUE})
    """), {"id": req["id"]})
    if not expired:
        return req
    req = _lock(connection, req["id"])
    cards = connection.execute(text("SELECT * FROM cards WHERE request_id=:id ORDER BY id FOR NO KEY UPDATE"),
                               {"id": req["id"]}).mappings().all()
    for row in cards:
        card = dict(row)
        if card["status"] == "on_hold" and connection.scalar(text("SELECT :until<=CURRENT_DATE"), {"until": card["hold_until"]}):
            card = dict(connection.execute(text("""
                UPDATE cards SET status='pending',hold_until=NULL,version=version+1,updated_at=clock_timestamp()
                WHERE id=:id RETURNING *
            """), {"id": card["id"]}).mappings().one())
            if card["kind"] == "director_report" and req["type"] == "consultation":
                record(connection, req, "resumed", card=card, automatic=True)
            else:
                set_status(connection, req, "awaiting_review", action="resumed", card=card, automatic=True)
        if req["status"] != "awaiting_review":
            continue
        reset = connection.execute(text("""
            UPDATE consultation_slots SET status='proposed',chosen_at=NULL
            WHERE card_id=:id AND status='chosen_by_parent' AND chosen_at<=now()-interval '24 hours' RETURNING id
        """), {"id": card["id"]}).all()
        if reset:
            set_status(connection, req, "needs_info", action="slot_hold_expired", card=card)
    return req


def _hold_until(connection, req):
    return connection.scalar(text("""
        SELECT hold_until FROM cards WHERE request_id=:id AND org_id=:org AND status='on_hold'
          AND (kind<>'director_report' OR :type<>'consultation')
        ORDER BY created_at,id LIMIT 1
    """), {"id": req["id"], "org": req["org_id"], "type": req["type"]})


def sweep_expired_requests():
    """조회가 없어도 보류 예정일·상담 체크 만료를 같은 상태 전이로 처리해요."""
    with transaction() as connection:
        if not connection.scalar(text(
            "SELECT pg_try_advisory_xact_lock(hashtextextended('requests:expiry',0))"
        )):
            return 0
        rows = connection.execute(text("""
            SELECT r.* FROM requests r WHERE EXISTS (
                SELECT 1 FROM cards c WHERE c.request_id=r.id AND (
                    (c.status='on_hold' AND c.hold_until<=CURRENT_DATE) OR
                    (r.status='awaiting_review' AND EXISTS (
                        SELECT 1 FROM consultation_slots s WHERE s.card_id=c.id
                          AND s.status='chosen_by_parent' AND s.chosen_at<=now()-interval '24 hours'))))
            ORDER BY r.id FOR NO KEY UPDATE OF r SKIP LOCKED
        """)).mappings().all()
        for row in rows:
            _expire(connection, dict(row))
        return len(rows)


def choices(user, request_id, body):
    from app.modules.consultations.bookings import lock_resources
    from app.modules.consultations.slots import propose_slots

    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = _expire(connection, _lock(connection, request_id))
        if req["type"] != "consultation" or req["status"] != "needs_info":
            raise ApiError(409, "INVALID_TRANSITION")
        card = connection.execute(text("""
            SELECT * FROM cards WHERE request_id=:id AND kind='consult_slots'
              AND status IN ('pending','in_review','unassigned') ORDER BY created_at DESC,id DESC
            LIMIT 1 FOR NO KEY UPDATE
        """), {"id": request_id}).mappings().one_or_none()
        if card is None:
            raise ApiError(409, "INVALID_TRANSITION")
        current_round = connection.scalar(text("SELECT coalesce(max(round),0) FROM consultation_slots WHERE card_id=:id"),
                                          {"id": card["id"]})
        slots = connection.execute(text("""
            SELECT * FROM consultation_slots WHERE card_id=:id AND status IN ('proposed','chosen_by_parent')
            ORDER BY round,rank FOR NO KEY UPDATE
        """), {"id": card["id"]}).mappings().all()
        if body.none_fit:
            connection.execute(text("UPDATE consultation_slots SET status='discarded' WHERE card_id=:id"),
                               {"id": card["id"]})
            slots = propose_slots(connection, req, card, card["assignee_id"], current_round + 1,
                                  preferred_times=body.preferred_times)
            record(connection, req, "info_requested", card=card, actor_type="user", actor_id=user.id,
                   preferred_times=body.preferred_times)
        else:
            selected = [row for row in slots if row["id"] in body.slot_ids]
            if len(selected) != len(body.slot_ids):
                scope._checked(user, None, False, "slot", body.slot_ids)
            lock_resources(connection, selected)
            for row in selected:
                if connection.scalar(text("SELECT :start<=clock_timestamp()"), {"start": row["period"].lower}):
                    raise ApiError(409, "SLOT_PAST")
                taken = connection.scalar(text("""
                    SELECT EXISTS (
                      SELECT 1 FROM consultation_bookings b
                      WHERE b.org_id=:org AND b.status='confirmed' AND b.request_id<>:request
                        AND (b.teacher_id=:teacher OR b.room_id=:room)
                        AND tstzrange(lower(b.period),coalesce(b.expected_end_at,upper(b.period)),'[)') && :period
                      UNION ALL
                      SELECT 1 FROM consultation_slots s JOIN cards c ON c.id=s.card_id
                      WHERE s.org_id=:org AND c.request_id<>:request AND s.status='chosen_by_parent'
                        AND s.chosen_at>clock_timestamp()-interval '24 hours'
                        AND (s.teacher_id=:teacher OR s.room_id=:room) AND s.period && :period)
                """), {"org": user.org_id, "request": request_id, "teacher": row["teacher_id"],
                       "room": row["room_id"], "period": row["period"]})
                if taken:
                    raise ApiError(409, "SLOT_TAKEN")
            connection.execute(text("""
                UPDATE consultation_slots SET status='proposed',chosen_at=NULL
                WHERE card_id=:id AND status='chosen_by_parent'
            """), {"id": card["id"]})
            slots = [dict(connection.execute(text("""
                UPDATE consultation_slots SET status='chosen_by_parent',chosen_at=clock_timestamp()
                WHERE id=:id RETURNING id,status
            """), {"id": row["id"]}).mappings().one()) for row in selected]
            set_status(connection, req, "awaiting_review", action="checked", card=card,
                       actor_type="user", actor_id=user.id)
        return {"slots": [dict(row) for row in slots], "request": {
            key: req[key] for key in ("id", "status", "parent_confirmed_at")}}


def source_note(connection, req):
    if req["source_note_id"] is None:
        return None
    row = connection.execute(text("SELECT id AS note_id,note_date FROM daily_notes WHERE id=:id AND org_id=:org"),
                             {"id": req["source_note_id"], "org": req["org_id"]}).mappings().one_or_none()
    return dict(row) if row else None


def detail(user, request_id):
    with transaction() as connection:
        req = dict(scope.request_in_scope(user, request_id, connection=connection))
        req = _expire(connection, req)
        if req["type"] in CARE_REQUEST_TYPES:
            # 대화와 입력 판을 같은 순간으로 읽어요. 새 글이 판 조회 사이에 끼지 않게 해요.
            req = _lock(connection, request_id)
        values = {"id": request_id, "org": user.org_id, "parent": user.role == "parent"}
        messages = connection.execute(text("""
            SELECT m.id,m.sender_type,CASE WHEN m.sender_type='user' THEN u.role END AS sender_role,m.body,m.created_at
            FROM request_messages m LEFT JOIN users u ON (u.id,u.org_id)=(m.sender_id,m.org_id)
            WHERE m.request_id=:id AND m.org_id=:org ORDER BY m.id
        """), values).mappings().all()
        label = parent_label if user.role == "parent" else staff_label
        timeline = []
        for event in connection.execute(text("""
            SELECT to_status,detail,created_at FROM events WHERE request_id=:id AND org_id=:org AND to_status IS NOT NULL ORDER BY id
        """), values).mappings():
            name = label(event["to_status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                         cancelled_by_parent=event["detail"].get("cancelled_by_parent", False))
            if not timeline or timeline[-1]["label"] != name:
                timeline.append({"label": name, "at": event["created_at"]})
        consultation = None
        if req["type"] == "consultation":
            slots = connection.execute(text("""
                SELECT s.id,lower(s.period) AS start,upper(s.period) AS end,r.name AS room,s.status
                FROM consultation_slots s JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
                JOIN rooms r ON (r.id,r.org_id)=(s.room_id,s.org_id)
                WHERE c.request_id=:id AND c.org_id=:org AND s.status<>'discarded' ORDER BY s.round,s.rank,s.id
            """), values).mappings().all()
            booking = connection.execute(text("""
                SELECT b.id,b.mode,lower(b.period) AS start,upper(b.period) AS end,r.name AS room
                FROM consultation_bookings b JOIN rooms r ON (r.id,r.org_id)=(b.room_id,b.org_id)
                WHERE b.request_id=:id AND b.org_id=:org AND b.status='confirmed'
            """), values).mappings().one_or_none()
            def period(row):
                return {"id": row["id"], "period": {"start": row["start"], "end": row["end"]}, "room": row["room"]}
            consultation = {"slots": [period(row) | {"status": row["status"]} for row in slots],
                            "booking": period(booking) | {"mode": booking["mode"]} if booking else None}
        rejection = connection.execute(text("""
            SELECT a.reason_code,a.reason_text FROM approvals a JOIN cards c ON (c.id,c.org_id)=(a.card_id,a.org_id)
            WHERE c.request_id=:id AND c.org_id=:org AND a.decision='dismiss' ORDER BY a.id DESC LIMIT 1
        """), values).mappings().one_or_none() if req["status"] == "rejected" else None
        sources = connection.execute(text("""
            SELECT d.title AS document_title,ch.location,d.effective_from
            FROM cards c JOIN card_evidence e ON (e.card_id,e.org_id)=(c.id,c.org_id)
            JOIN document_chunks ch ON (ch.id,ch.org_id)=(e.chunk_id,e.org_id)
            JOIN documents d ON (d.id,d.org_id)=(ch.document_id,ch.org_id)
            WHERE c.request_id=:id AND c.org_id=:org AND (NOT :parent OR d.visibility IN ('parents','all'))
              AND EXISTS (SELECT 1 FROM approvals a WHERE (a.card_id,a.org_id)=(c.id,c.org_id)
                          AND a.decision IN ('approve','edit_approve'))
              AND (d.doc_type<>'law' OR d.source<>'public_api'
                   OR (split_part(d.title,' ',1)<>'' AND strpos(coalesce(c.draft->>'text',''),split_part(d.title,' ',1))>0))
            ORDER BY c.created_at,c.id,e.rank,ch.id
        """), values).mappings().all() if req["status"] in ("sent_or_booked", "completed") else []
        care_state = care.view(connection, req) if req["type"] in CARE_REQUEST_TYPES else None
        if care_state:
            req["missing_fields"] = care_state["missing_fields"]
            rejection = care_state["rejection"] if req["status"] == "rejected" else None
        return {"request": {**{key: req[key] for key in (
                    "id", "type", "title", "status", "missing_fields", "parent_confirmed_at", "created_at", "updated_at")},
                    "status_label": label(req["status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                                          cancelled_by_parent=bool(care_state and care_state["cancelled_by_parent"])),
                    "hold_until": _hold_until(connection, req), "source_note": source_note(connection, req)},
                "messages": [dict(row) for row in messages], "sources": [dict(row) for row in sources],
                "timeline": timeline, "consultation": consultation,
                "care": care_state, "rejection": dict(rejection) if rejection else None}


def listing(user, status, page, size, sort, answered_by=None, classroom_id=None, type=None):
    if user.role != "parent":
        return staff_listing(user, status, page, size, sort, answered_by, classroom_id, type)
    with transaction() as connection:
        # 본인 요청의 만료를 먼저 반영한 뒤 상태·정렬·쪽 나누기를 적용해요.
        rows = connection.execute(text("""
            SELECT * FROM requests WHERE org_id=:org AND requester_id=:user
              ORDER BY id
        """), {"org": user.org_id, "user": user.id}).mappings().all()
        due = _expire_due(connection, user.org_id, [row["id"] for row in rows])
        requests = [_expire(connection, dict(row)) if row["id"] in due else dict(row) for row in rows]
        requests = [req for req in requests if status is None or req["status"] == status]
        requests.sort(key=lambda req: (req[sort.lstrip("-")], str(req["id"])), reverse=sort.startswith("-"))
        items = []
        for req in requests[(page-1)*size:page*size]:
            action = None
            if req["status"] == "needs_info":
                action = "시간을 골라 주세요" if req["type"] == "consultation" else "정보를 더 알려 주세요"
            if req["type"] == "complaint" and req["status"] == "sent_or_booked" and req["parent_confirmed_at"] is None:
                action = "답변을 확인해 주세요"
            items.append({**{key: req[key] for key in ("id", "type", "title", "status", "updated_at")},
                          "status_label": parent_label(req["status"], req["type"], req["assignee_id"], req["parent_confirmed_at"],
                                                       cancelled_by_parent=care.view(connection, req)["cancelled_by_parent"]
                                                       if req["type"] in CARE_REQUEST_TYPES and req["status"] == "rejected" else False),
                          "next_action": action,
                          "hold_until": _hold_until(connection, req)})
        return {"items": items, "total": len(requests), "page": page, "size": size}


def staff_listing(user, status, page, size, sort, answered_by, classroom_id, type):
    with transaction() as connection:
        if classroom_id:
            scope.classroom_in_scope(user, classroom_id, connection=connection)
        rows = connection.execute(text("""
            SELECT r.*,c.display_name AS child_name,u.display_name AS requester_name,
                CASE WHEN EXISTS (SELECT 1 FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
                    AND e.action='out_of_scope_answered') THEN 'agent'
                WHEN r.status IN ('sent_or_booked','completed') OR EXISTS (
                    SELECT 1 FROM events e WHERE e.org_id=r.org_id AND e.request_id=r.id
                    AND e.to_status IN ('sent_or_booked','completed')) THEN 'staff' END AS answered_by
            FROM requests r
            LEFT JOIN children c ON (c.id,c.org_id)=(r.child_id,r.org_id)
            JOIN users u ON (u.id,u.org_id)=(r.requester_id,r.org_id)
            WHERE r.org_id=:org
              AND (CAST(:class AS uuid) IS NULL OR r.classroom_id=CAST(:class AS uuid))
              AND (CAST(:type AS text) IS NULL OR r.type=:type)
              AND (:director OR EXISTS (SELECT 1 FROM classroom_staff s
                WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id AND s.user_id=:user
                  AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                  AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE))
                -- 다른 반 요청도 카드를 재배정받았으면 보여요(상세 request_in_scope와 같은 예외, 기획서 2.4).
                OR EXISTS (SELECT 1 FROM cards k WHERE k.org_id=r.org_id AND k.request_id=r.id AND k.assignee_id=:user))
            ORDER BY r.id
        """), {"org": user.org_id, "class": classroom_id, "type": type,
               "user": user.id, "director": user.role == "director"}).mappings().all()
        requests = []
        # 요청마다 만료 조회를 따로 하지 않고, 만료될 요청만 한 번에 골라 처리해요(성주 #365 리뷰).
        due = _expire_due(connection, user.org_id, [row["id"] for row in rows])
        for row in rows:
            req = dict(row)
            if req["id"] in due:
                req.update(_expire(connection, req))
            if (status is None or req["status"] == status) and (answered_by is None or req["answered_by"] == answered_by):
                requests.append(req)
        requests.sort(key=lambda r: (r[sort.lstrip("-")], str(r["id"])), reverse=sort.startswith("-"))
        items = []
        for req in requests[(page-1)*size:page*size]:
            is_care = req["type"] in CARE_REQUEST_TYPES
            cancelled = care.view(connection, req)["cancelled_by_parent"] if is_care and req["status"] == "rejected" else False
            items.append({**{k: req[k] for k in ("id", "type", "title", "status", "updated_at", "classroom_id",
                                               "child_id", "child_name", "requester_name", "answered_by")},
                          "intent": request_intent(req["type"], req["intent"]),
                          "status_label": staff_label(req["status"], req["type"], cancelled_by_parent=cancelled),
                          "next_action": ("confirm" if req["status"] == "received" else
                                          "complete" if req["status"] == "assigned" else None) if is_care else None,
                          "hold_until": _hold_until(connection, req)})
        return {"items": items, "total": len(requests), "page": page, "size": size}


def message(user, request_id, body, *, background_tasks):
    reopened = False
    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        require_complete(user)
        req = _expire(connection, _lock(connection, request_id))
        if req["status"] in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION")
        msg = dict(connection.execute(text("""
            INSERT INTO request_messages (org_id,request_id,sender_type,sender_id,body)
            VALUES (:org,:id,'user',:user,:body) RETURNING id,sender_type,body,created_at
        """), {"org": user.org_id, "id": request_id, "user": user.id, "body": body}).mappings().one()) | {
            "sender_role": user.role}
        connection.execute(text("UPDATE requests SET updated_at=clock_timestamp() WHERE id=:id"), {"id": request_id})
        if req["type"] in CARE_REQUEST_TYPES:
            version = care.view(connection, req)["version"] + 1
            set_status(connection, req, "received", action="message_added", actor_type="user", actor_id=user.id,
                       care_message=True, message_id=msg["id"], version=version)
            from app.modules.daily_notes.notes import care_changed
            care_changed(connection, req, "care_message")
        else:
            record(connection, req, "message_added", actor_type="user", actor_id=user.id, message_id=msg["id"])
        if req["type"] in ("inquiry", "complaint") and (req["status"] == "sent_or_booked" or (
                req["status"] in ("awaiting_review", "escalated") and connection.scalar(text("""
                    SELECT EXISTS (SELECT 1 FROM cards WHERE request_id=:id AND kind='reply_draft'
                                   AND draft ? 'previous_text')
                """), {"id": request_id}))):
            row = connection.execute(text("""
                SELECT * FROM cards WHERE request_id=:id AND kind='reply_draft' ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE
            """), {"id": request_id}).mappings().one_or_none()
            if row is None:
                from app.modules.requests.agent_stub import homeroom_teacher, new_card
                req["assignee_id"] = homeroom_teacher(connection, req)
                connection.execute(text("UPDATE requests SET assignee_id=:teacher WHERE id=:id"),
                                   {"id": request_id, "teacher": req["assignee_id"]})
                card = new_card(connection, req, "reply_draft", req["assignee_id"], {"previous_text": "", "text": ""})
            else:
                draft = {**row["draft"], "previous_text": row["draft"].get("text") or row["draft"].get("previous_text", ""), "text": ""}
                card = dict(connection.execute(text("""
                    UPDATE cards SET status=CASE WHEN assignee_id IS NULL THEN 'unassigned' ELSE 'pending' END,
                        closed_at=NULL,hold_until=NULL,version=version+1,updated_at=clock_timestamp(),
                        draft=CAST(:draft AS jsonb),check_result=NULL WHERE id=:id RETURNING *
                """), {"id": row["id"], "draft": json.dumps(draft)}).mappings().one())
            reopened = True
            req["parent_confirmed_at"] = None
            connection.execute(text("UPDATE requests SET parent_confirmed_at=NULL WHERE id=:id"), {"id": request_id})
            set_status(connection, req, "escalated" if req["risk_level"] == "urgent" else "awaiting_review",
                       action="returned", card=card, actor_type="user", actor_id=user.id)
    if reopened:  # 커밋한 뒤 처음 초안과 같은 일꾼이 새 글까지 넣은 대화로 다시 써요. 실패하면 빈 초안 그대로예요
        dispatch("redraft", request_id, background_tasks)
    return {"message": msg}


def confirm(user, request_id):
    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = _lock(connection, request_id)
        if req["type"] != "complaint" or req["status"] != "sent_or_booked":
            raise ApiError(409, "INVALID_TRANSITION")
        if req["parent_confirmed_at"] is None:
            req.update(connection.execute(text("""
                UPDATE requests SET parent_confirmed_at=clock_timestamp(),updated_at=clock_timestamp()
                WHERE id=:id RETURNING *
            """), {"id": request_id}).mappings().one())
            record(connection, req, "parent_confirmed", actor_type="user", actor_id=user.id)
        return {"request": {key: req[key] for key in ("id", "status", "parent_confirmed_at")}}


def stream(user, request_id):
    from app.modules.requests.streams import stream_request
    return stream_request(user, request_id)
