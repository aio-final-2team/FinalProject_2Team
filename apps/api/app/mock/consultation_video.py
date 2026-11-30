"""모의 예약도 참여자·시간 창을 검사한 뒤 방 주소를 줘요."""

from app.core import consultation_video as rules
from app.core.errors import ApiError
from app.mock import store
from app.mock.notifications import create


def _booking(user, booking_id, *, joining=False):
    booking = store.state().bookings.get(booking_id)
    if booking is None or booking.org_id != user.org_id:
        store.deny(user)
    req = store.state().requests[booking.request_id]
    allowed = user.role == "teacher" and booking.teacher_id == user.id
    if joining and user.role == "parent":
        child = store.state().children.get(req.child_id)
        allowed = child is not None and child.org_id == user.org_id and user.id in child.guardian_ids
    if not allowed:
        store.add_event(req, "permission_denied", actor_type="user", actor_id=user.id,
                        resource="booking", resource_id=str(booking_id))
        raise ApiError(403, "FORBIDDEN_ROLE")
    return booking, req


def change_mode(user, booking_id, mode, *, now=None):
    with store._lock:
        booking, req = _booking(user, booking_id)
        rules.check(booking.__dict__, now or store.now())
        if booking.mode != mode:
            event = store.add_event(req, "consultation_mode_changed", actor_type="user", actor_id=user.id,
                                    booking_id=str(booking_id), mode=mode)
            create(event, req.requester_id, "consultation_booked", rules.mode_message(mode))
            booking.mode, booking.video_room = mode, rules.new_room() if mode == "video" else None
        return {"id": booking_id, "mode": mode}


def join(user, booking_id, *, now=None):
    with store._lock:
        booking, req = _booking(user, booking_id, joining=True)
        result = rules.check(booking.__dict__, now or store.now(), joining=True, user=user)
        store.add_event(req, "consultation_joined", actor_type="user", actor_id=user.id, booking_id=str(booking_id))
        return result
