"""확정한 상담을 담임이나 보호자가 이유를 적고 취소하거나, 같은 대화에서 시간을 다시 잡아요."""

from datetime import datetime

from sqlalchemy import text

from app.api.labels import parent_label, staff_label
from app.core import scope
from app.core.constants import consultation_cancel_body
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.consultations.bookings import expected_start_at, lock_resources
from app.modules.notifications.notifications import enqueue
from app.modules.requests.events import record, set_status


def _actor(connection, user, booking, req):
    """담임은 예약 담임 본인, 보호자는 그 아이의 현재 보호자만 취소할 수 있어요."""
    if user.role == "parent":
        if req["child_id"] and scope._guardian(connection, user, req["child_id"]):
            return "parent"
        # 거부 오류로 바깥 트랜잭션이 취소돼도 접근 이력은 남아요.
        with transaction() as audit:
            record(audit, {"id": req["id"], "org_id": user.org_id}, "permission_denied", actor_type="user",
                   actor_id=user.id, resource="booking", resource_id=str(booking["id"]))
        raise ApiError(403, "FORBIDDEN_ROLE")
    scope.request_in_scope(user, req["id"], connection=connection)
    if user.role != "teacher" or booking["teacher_id"] != user.id:
        raise ApiError(403, "FORBIDDEN_ROLE")
    scope.classroom_in_scope(user, req["classroom_id"], connection=connection)
    return "teacher"


def _started(connection, row, now):
    """예정 시작이나 앞 상담 지연으로 늦춰진 예상 시작이 지났거나, 화상 입장·녹음(켰다 끈 것 포함)·상담 기록이 있으면 시작한 상담이에요."""
    if now >= max(row["period"].lower, expected_start_at(connection, row, now) or row["period"].lower):
        return True
    return connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM events WHERE org_id=:org AND request_id=:request
                       AND action IN ('consultation_joined','consultation_recording_changed')
                       AND detail->>'booking_id'=CAST(:id AS text))
            OR EXISTS (SELECT 1 FROM consultation_notes WHERE org_id=:org AND booking_id=:id)
    """), {"org": row["org_id"], "request": row["request_id"], "id": row["id"]})


def _booking(connection, user, booking_id):
    """취소할 예약과 요청, 누른 사람을 확인해요."""
    initial = connection.execute(text("SELECT * FROM consultation_bookings WHERE id=:id AND org_id=:org"),
                                 {"id": booking_id, "org": user.org_id}).mappings().one_or_none()
    if initial is None:
        scope._checked(user, None, False, "booking", booking_id)
    first = dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"),
                                    {"id": initial["request_id"]}).mappings().one())
    return initial, first, _actor(connection, user, initial, first)


def _wish(user, booking_id, now, *, change=None):
    """다시 잡을 때 쓸 희망 시간이에요. AI를 기다리는 동안 DB를 붙잡지 않게 글만 꺼내고 연결을 돌려준 뒤에 읽어요."""
    from app.modules.consultations import slot_audit, slots as timetable
    from app.modules.documents.ports import closed_spans

    with transaction() as connection:
        initial, first, _ = _booking(connection, user, booking_id)
        if initial["status"] != "confirmed":
            raise ApiError(409, "INVALID_TRANSITION")
        # 처음 읽어 둔 희망이 있으면 다시 써요. 상담 사연이 든 글은 그 기록이 없을 때만 읽어요.
        known = slot_audit.last_wish(connection, user.org_id, first["id"], now.date())
        wanted = timetable.wish_text(connection, first)
        change = timetable.nameless(connection, first, change)
        closed = closed_spans(connection, user.org_id, unconfirmed=True)
    wish = timetable.read_preference(wanted, now, closed=closed, written_on=first.get("created_at")) if known is None else known
    if change:
        wish = timetable.continue_preference(wish, timetable.read_preference(change, now, closed=closed, previous=wish))
    return timetable.settle_wish(wish, now.date(), closed) or {}


def cancel(user, booking_id, reason, reschedule=False, *, now=None):
    from app.modules.cards import cards
    from app.modules.orchestration import store
    from app.modules.requests import requests as intake

    now = (now or datetime.now(KST)).astimezone(KST)
    preference = _wish(user, booking_id, now, change=reason if user.role == "parent" else None) if reschedule else None
    with transaction() as connection:
        initial, first, by = _booking(connection, user, booking_id)
        is_a = store.started_design(connection, "request", first["id"]) == "a"
        # 점검·지연 기록과 직렬화하고 요청 → (배정 → 카드) → 담임·상담실 → 예약 순서를 맞춰요.
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('consult:reminders',0))"))
        req = intake._lock(connection, first["id"])
        card_id = connection.scalar(text("SELECT card_id FROM consultation_slots WHERE id=:id AND org_id=:org"),
                                    {"id": initial["slot_id"], "org": user.org_id}) if reschedule else None
        if reschedule and not card_id:  # 후보 없이 만든 예약은 다시 열 카드가 없어요.
            raise ApiError(409, "INVALID_TRANSITION")
        dispatches = connection.scalars(text("""
            SELECT DISTINCT dispatch_id FROM agent_reviews WHERE org_id=:org AND card_id=:card AND kind='consult_slots'
            ORDER BY dispatch_id
        """), {"org": user.org_id, "card": card_id}).all() if card_id else []
        for key in dispatches:
            store.get_dispatch(connection, user.org_id, key, lock=True)
        card = cards.commands.get_card(connection, user.org_id, card_id, lock=True) if card_id else None
        lock_resources(connection, [initial])
        row = connection.execute(text("SELECT * FROM consultation_bookings WHERE id=:id FOR UPDATE"),
                                 {"id": booking_id}).mappings().one()
        if row["status"] != "confirmed" or req["status"] != "sent_or_booked" or _started(connection, row, now):
            raise ApiError(409, "INVALID_TRANSITION")
        connection.execute(text("UPDATE consultation_bookings SET status='cancelled' WHERE id=:id"), {"id": booking_id})
        connection.execute(text("UPDATE consultation_slots SET status='discarded' WHERE id=:id AND org_id=:org"),
                           {"id": row["slot_id"], "org": row["org_id"]})
        # 아직 보내지 않은 확정 알림은 취소된 상담을 알리지 않도록 막아요.
        connection.execute(text("""
            UPDATE notifications SET status='held',last_error='CONSULTATION_CANCELLED'
            WHERE org_id=:org AND request_id=:request AND kind='consultation_booked' AND status='pending'
        """), {"org": row["org_id"], "request": req["id"]})
        detail = dict(actor_type="user", actor_id=user.id, cancelled_by=by, booking_id=str(booking_id),
                      reason_text=reason, rescheduled=reschedule, **({"wish": preference} if reschedule else {}))
        if not reschedule:
            cards.close_written(connection, req)
            set_status(connection, req, "rejected", action="cancelled", **detail)
        else:
            cards.reopen(connection, card)
            set_status(connection, req, "needs_info", action="cancelled", card=card, **detail)
            candidates = intake.reoffer_candidates(connection, req, card, dispatches, now, preference) if is_a else None
            intake.reoffer(connection, req, card, candidates, preference=preference, round_no=1 + connection.scalar(text(
                               "SELECT coalesce(max(round),0) FROM consultation_slots WHERE card_id=:id"), {"id": card_id}))
        label = parent_label if user.role == "parent" else staff_label
        return {"booking": {"id": booking_id, "status": "cancelled"},
                "request": {"id": req["id"], "status": req["status"],
                            "status_label": label(req["status"], "consultation", req["assignee_id"],
                                                  consult_cancelled=not reschedule)}}


def notify(connection, event, req):
    """담임이 취소하면 신청 보호자에게, 보호자가 취소하면 담임에게(신청자가 아니면 신청자에게도) 한 번 알려요."""
    detail = event["detail"]
    booking = connection.execute(text("""
        SELECT teacher_id,mode,lower(period) AS start,upper(period) AS end FROM consultation_bookings
        WHERE id=CAST(:id AS uuid) AND org_id=:org
    """), {"id": detail["booking_id"], "org": req["org_id"]}).mappings().one()
    recipients = [req["requester_id"]] if detail["cancelled_by"] == "teacher" else [booking["teacher_id"]] + (
        [req["requester_id"]] if event["actor_id"] != req["requester_id"] else [])
    for recipient in recipients:
        body = consultation_cancel_body(booking["start"], booking["end"], booking["mode"], detail["reason_text"],
                                        detail["rescheduled"], recipient != booking["teacher_id"])
        enqueue(connection, event, req, recipient, "consultation_cancelled", body)


def cancelled(connection, org_id, request_ids):
    """마지막으로 닫힌 이력이 상담 취소인 요청이에요. 목록·상세의 '상담 취소됨' 표시에 써요."""
    return set(connection.scalars(text("""
        SELECT request_id FROM (SELECT DISTINCT ON (request_id) request_id,action FROM events
            WHERE org_id=:org AND request_id=ANY(CAST(:ids AS uuid[])) AND to_status='rejected'
            ORDER BY request_id,id DESC) last WHERE action='cancelled'
    """), {"org": org_id, "ids": [str(i) for i in request_ids]}))


def is_cancelled(connection, req):
    """한 요청 화면용: 라벨이 바뀌는 건 상담이 닫혔을 때뿐이라 그때만 이력을 읽어요."""
    return req["type"] == "consultation" and req["status"] == "rejected" and req["id"] in cancelled(
        connection, req["org_id"], [req["id"]])


def history(connection, org_id, request_id):
    """취소 이력을 오래된 순으로 돌려줘요. 보호자 글에 섞지 않고 이력에서 바로 읽어요."""
    return [{"id": r["id"], "booking_id": r["booking_id"], "period": {"start": r["start"], "end": r["end"]},
             "mode": r["mode"], "reason": r["reason"], "cancelled_by": r["cancelled_by"],
             "cancelled_at": r["cancelled_at"], "rescheduled": r["rescheduled"]}
            for r in connection.execute(text("""
        SELECT e.id,b.id AS booking_id,lower(b.period) AS start,upper(b.period) AS end,b.mode,
               e.detail->>'reason_text' AS reason,e.detail->>'cancelled_by' AS cancelled_by,
               e.created_at AS cancelled_at,coalesce((e.detail->>'rescheduled')::boolean,false) AS rescheduled
        FROM events e JOIN consultation_bookings b ON (b.id,b.org_id)=(CAST(e.detail->>'booking_id' AS uuid),e.org_id)
        WHERE e.org_id=:org AND e.request_id=:id AND e.action='cancelled' ORDER BY e.id
    """), {"org": org_id, "id": request_id}).mappings()]
