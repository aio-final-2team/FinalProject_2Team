"""모의 시연도 같은 규칙으로 확정한 상담을 취소하거나 다시 잡아요."""

from uuid import UUID

from app.api.labels import parent_label, staff_label
from app.core.constants import consultation_cancel_body
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import store
from app.mock.consultation_video import expected_start_at
from app.mock.notifications import create


def _actor(user, booking, req):
    if user.role == "parent":
        child = store.state().children.get(req.child_id)
        if child is not None and user.id in child.guardian_ids:
            return "parent"
        store.add_event(req, "permission_denied", actor_type="user", actor_id=user.id,
                        resource="booking", resource_id=str(booking.id))
        raise ApiError(403, "FORBIDDEN_ROLE")
    store.request_in_scope(user, req.id)
    if user.role != "teacher" or booking.teacher_id != user.id:
        raise ApiError(403, "FORBIDDEN_ROLE")
    store.classroom_in_scope(user, req.classroom_id)
    return "teacher"


def _started(booking, req, now):
    begins = max(booking.period["start"], expected_start_at(booking, now) or booking.period["start"])
    return (now >= begins or booking.id in store.state().consultation_notes
            or any(e.action in ("consultation_joined", "consultation_recording_changed")
                   and e.detail.get("booking_id") == str(booking.id)
                   for e in store.events_of(req.id)))


def cancel(user, booking_id, reason, reschedule=False, *, now=None):
    now = (now or store.now()).astimezone(KST)
    with store._lock:
        state = store.state()
        booking = state.bookings.get(booking_id)
        if booking is None or booking.org_id != user.org_id:
            store.deny(user)
        req = state.requests[booking.request_id]
        by = _actor(user, booking, req)
        if booking.status != "confirmed" or req.status != "sent_or_booked" or _started(booking, req, now):
            raise ApiError(409, "INVALID_TRANSITION")
        slot = state.slots.get(booking.slot_id)
        if reschedule and slot is None:
            raise ApiError(409, "INVALID_TRANSITION")
        booking.status = "cancelled"
        if slot:
            slot.status = "discarded"
        for n in state.notifications.values():
            if n.request_id == req.id and n.kind == "consultation_booked" and n.status == "pending":
                n.status = "held"
        detail = dict(actor_type="user", actor_id=user.id, cancelled_by=by, booking_id=str(booking_id),
                      reason_text=reason, rescheduled=reschedule)
        if not reschedule:
            store.set_request_status(req, "rejected", action="cancelled", **detail)
        else:
            from app.mock.cards import touch

            card = state.cards[slot.card_id]
            card.status, card.closed_at, card.hold_until = "pending", None, None
            touch(card)
            store.set_request_status(req, "needs_info", action="cancelled", card=card, **detail)
            wanted = next((e.detail["preferred_times"] for e in reversed(store.events_of(req.id))
                           if "preferred_times" in e.detail), None)
            from app.modules.consultations.slots import fallback_preference
            if by == "parent" and fallback_preference(reason, store.now()):
                wanted = reason  # 보호자가 바꾸는 이유에 원하는 때를 적었으면 그게 가장 새 희망(DB판 _wish와 같음)
            for old in store.slots_of_request(req.id):
                if old.card_id == card.id and old.status in ("proposed", "chosen_by_parent"):
                    old.status = "discarded"
            round_no = max((s.round for s in store.slots_of_request(req.id) if s.card_id == card.id), default=0)
            store._propose_slots(card, card.assignee_id, round_no + 1, preferred_times=wanted)
        label = parent_label if user.role == "parent" else staff_label
        return {"booking": {"id": booking_id, "status": "cancelled"},
                "request": {"id": req.id, "status": req.status,
                            "status_label": label(req.status, "consultation", req.assignee_id,
                                                  consult_cancelled=not reschedule)}}


def notify(ev, req):
    booking = store.state().bookings[UUID(ev.detail["booking_id"])]
    recipients = [req.requester_id] if ev.detail["cancelled_by"] == "teacher" else [booking.teacher_id] + (
        [req.requester_id] if ev.actor_id != req.requester_id else [])
    for recipient in recipients:
        body = consultation_cancel_body(**booking.period, mode=booking.mode, reason=ev.detail["reason_text"],
                                        rescheduled=ev.detail["rescheduled"], to_parent=recipient != booking.teacher_id)
        create(ev, recipient, "consultation_cancelled", body)


def cancelled(request_ids):
    last = {}
    for e in store.state().events:
        if e.to_status == "rejected" and e.request_id in request_ids:
            last[e.request_id] = e.action
    return {request_id for request_id, action in last.items() if action == "cancelled"}


def is_cancelled(req):
    return req.type == "consultation" and req.status == "rejected" and req.id in cancelled({req.id})


def history(request_id):
    bookings = store.state().bookings
    return [{"id": e.id, "booking_id": bookings[b].id, "period": bookings[b].period, "mode": bookings[b].mode,
             "reason": e.detail["reason_text"], "cancelled_by": e.detail["cancelled_by"],
             "cancelled_at": e.created_at, "rescheduled": e.detail["rescheduled"]}
            for e in store.events_of(request_id) if e.action == "cancelled"
            if (b := UUID(e.detail["booking_id"])) in bookings]
