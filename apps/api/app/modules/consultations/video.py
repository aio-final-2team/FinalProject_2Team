"""예약 참여자에게만 화상 주소를 주고, 방식 변경·접속을 이력에 남겨요."""

from datetime import datetime

from app.core.pii_fields import pii_json, pii_text

from app.modules.consultations import slot_audit
from app.core import consultation_video as rules, scope
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.notifications.notifications import enqueue
from app.modules.requests.events import record


def _booking(connection, user, booking_id, *, joining=False):
    row = connection.execute(pii_text("""
        SELECT b.*,r.child_id FROM consultation_bookings b
        JOIN requests r ON (r.id,r.org_id)=(b.request_id,b.org_id)
        WHERE b.id=:id AND b.org_id=:org
    """, reads=('consultation_bookings.video_room',)), {"id": booking_id, "org": user.org_id}).mappings().one_or_none()
    if row is None:
        scope._checked(user, None, False, "booking", booking_id)
    allowed = user.role == "teacher" and row["teacher_id"] == user.id
    if joining and user.role == "parent":
        allowed = scope._guardian(connection, user, row["child_id"])
    if not allowed:
        # 거부 오류로 바깥 트랜잭션이 취소돼도 접근 이력은 남아요.
        with transaction() as audit:
            record(audit, {"id": row["request_id"], "org_id": user.org_id}, "permission_denied",
                   actor_type="user", actor_id=user.id, resource="booking", resource_id=str(booking_id))
        raise ApiError(403, "FORBIDDEN_ROLE")
    row = connection.execute(pii_text("SELECT * FROM consultation_bookings WHERE id=:id FOR UPDATE", reads=('consultation_bookings.video_room',)),
                             {"id": booking_id}).mappings().one()
    return {**row, "period": {"start": row["period"].lower, "end": row["period"].upper}}


def change_mode(user, booking_id, mode, *, now=None):
    with transaction() as connection:
        booking = _booking(connection, user, booking_id)
        rules.check(booking, now or datetime.now(KST))
        if booking["mode"] != mode:
            connection.execute(pii_text("UPDATE consultation_bookings SET mode=:mode,video_room=:room WHERE id=:id", writes={'room': 'consultation_bookings.video_room'}),
                               {"id": booking_id, "mode": mode, "room": rules.new_room() if mode == "video" else None})
            req = connection.execute(pii_json("SELECT * FROM requests WHERE id=:id", reads=('requests.title', 'requests.body', 'requests.care_detail')),
                                     {"id": booking["request_id"]}).mappings().one()
            event = record(connection, req, "consultation_mode_changed", actor_type="user", actor_id=user.id,
                           booking_id=str(booking_id), mode=mode)
            enqueue(connection, event, req, req["requester_id"], "consultation_booked", rules.mode_message(mode))
        return {"id": booking_id, "mode": mode}


def join(user, booking_id, *, now=None):
    with transaction() as connection, slot_audit.joining() as attempt:
        booking = _booking(connection, user, booking_id, joining=True)
        now = now or datetime.now(KST)
        slot_audit.matched(attempt, booking, now)
        result = rules.check(booking, now, joining=True, user=user)
        record(connection, {"id": booking["request_id"], "org_id": user.org_id}, "consultation_joined",
               actor_type="user", actor_id=user.id, booking_id=str(booking_id),
               **attempt, denied=False, denied_count=0, ticket_issued=True)
        return result
