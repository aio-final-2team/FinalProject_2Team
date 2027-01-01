"""학부모의 대화·시간 체크·회신 확인."""

from datetime import timedelta

from app.core.schedule import KST
from app.core.care_date import care_day
from app.core.errors import ApiError
from app.core.consents import require_complete
from app.core.care import request_intent, together
from app.core.constants import CARE_REQUEST_TYPES
from app.core.request_rules import waiting_state
from app.api.labels import notice_kinds, parent_label, resolution, staff_label, timeline_stage
from app.api.schemas.common import Period
from app.api.schemas.requests import (ConsultationOut, MessageOut, RequestDetailOut,
                                      RequestView, SlotOut, TimelineItem)
from app.mock import care, consultation_cancellation as cancellation, consultation_video, documents, store


def source_note(req):
    note = store.state().notes.get(req.source_note_id)
    return {"note_id": note.id, "note_date": note.note_date} if note and note.org_id == req.org_id else None


def _child_name(req):
    child = store.state().children.get(req.child_id)
    return child.display_name if child else None


def detail(user, request_id):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        label = parent_label if user.role == "parent" else staff_label
        timeline: list[TimelineItem] = []
        events = store.events_of(req.id)
        messages = store.messages_of(req.id)
        kinds = {} if user.role == "parent" else notice_kinds(
            [m.id for m in messages if m.sender_type == "agent"], ((e.action, e.detail) for e in events))
        for e in events:
            if e.to_status is None:
                continue
            text = label(e.to_status, req.type, req.assignee_id, req.parent_confirmed_at,
                         cancelled_by_parent=e.detail.get("cancelled_by_parent", False),
                         consult_cancelled=e.action == "cancelled")
            stage = timeline_stage(e.to_status)
            if not timeline or timeline[-1].label != text or timeline[-1].stage != stage:
                timeline.append(TimelineItem(label=text, at=e.created_at, stage=stage))
        consultation = None
        if req.type == "consultation":
            all_slots = store.slots_of_request(req.id)
            visible_slots = [
                s for s in all_slots if s.status != "discarded"
                and (s.status != "proposed" or not store.slot_conflicts(req.org_id, s.teacher_id, s.room_id, s.period, req.consult_mode))
            ]
            booking = consultation_video.confirmed(req.id)
            chosen_rows = sorted(
                (s for s in all_slots if s.chosen_at is not None),
                key=lambda s: (s.chosen_at, s.round, s.rank, s.id),
                reverse=True,
            )
            current_chosen = [s for s in visible_slots if s.status == "chosen_by_parent"]
            if booking:
                confirmed_slot = next((s for s in visible_slots if s.status == "confirmed"), None)
                group = ((confirmed_slot.card_id, confirmed_slot.round) if confirmed_slot
                         else ((chosen_rows[0].card_id, chosen_rows[0].round) if chosen_rows else None))
                chosen_slots = sorted(
                    (s for s in chosen_rows if (s.card_id, s.round) == group),
                    key=lambda s: (s.round, s.rank, s.id),
                ) if group else []
            elif current_chosen:
                chosen_slots = current_chosen
            elif req.status in ("completed", "rejected") and chosen_rows:
                group = (chosen_rows[0].card_id, chosen_rows[0].round)
                chosen_slots = sorted(
                    (s for s in chosen_rows if (s.card_id, s.round) == group),
                    key=lambda s: (s.round, s.rank, s.id),
                )
            else:
                chosen_slots = []
            consultation = ConsultationOut(slots=[
                SlotOut(id=s.id, period=Period(**s.period), room=store.room_name(s.room_id), status=s.status)
                for s in visible_slots
            ], chosen_slots=[
                SlotOut(id=s.id, period=Period(**s.period), room=store.room_name(s.room_id), status=s.status)
                for s in chosen_slots
            ], booking=booking, requested_mode=req.consult_mode,
                cancellations=cancellation.history(req.id), open_hours={"opens": "09:00", "closes": "18:00"},
                wishes=[{"text": e.detail["preferred_times"], "at": e.created_at} for e in events if e.detail.get("preferred_times")])
        care_state = care.view(req) if req.type in CARE_REQUEST_TYPES else None
        by_parent = bool(care_state and care_state["cancelled_by_parent"])
        consult_cancelled = cancellation.is_cancelled(req)
        return RequestDetailOut(
            request=RequestView(id=req.id, type=req.type, title=req.title, status=req.status,
                                resolution=resolution(req.status, by_parent, consult_cancelled),
                                assignee_role=(owner.role if (owner := store.get_user(req.assignee_id)) else None),
                                status_label=label(req.status, req.type, req.assignee_id, req.parent_confirmed_at,
                                                   cancelled_by_parent=by_parent,
                                                   consult_cancelled=consult_cancelled,
                                                   **({"intent": req.intent, "assignee_role": owner.role if owner else None} if user.role == "parent" else {})),
                                missing_fields=care_state["missing_fields"] if care_state else req.missing_fields,
                                hold_until=store.hold_until_of(req.id), parent_confirmed_at=req.parent_confirmed_at,
                                created_at=req.created_at, updated_at=req.updated_at, source_note=source_note(req),
                                child_id=req.child_id, child_name=_child_name(req)),
            messages=[MessageOut(id=m.id, sender_type=m.sender_type, sender_role=m.sender_role, sender_label=m.sender_label(user.id), body=m.body,
                                 created_at=m.created_at, scope_notice_kind=kinds.get(m.id)) for m in messages],
            timeline=timeline, consultation=consultation, linked=linked(req) if user.role == "parent" else [],
            care=care_state,
            rejection=(care_state["rejection"] if care_state else store.rejection_of(req.id))
                      if req.status == "rejected" else None,
            sources=[source for card in store.approved_cards_of(req.id)
                     for source in documents.evidence(card, parent=user.role == "parent")]
                     if req.status in ("sent_or_booked", "completed") else [],
        )


def message(user, request_id, body, *, background_tasks=None, all_days=False):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        if all_days and req.type in CARE_REQUEST_TYPES:
            days = sorted((r for r in day_group(req) if r.status not in ("completed", "rejected")), key=lambda r: r.id != request_id)
            for other in days[1:]:
                message(user, other.id, body)
            req = days[0] if days else req
        require_complete(user)
        if req.status in ("completed", "rejected"):
            raise ApiError(409, "INVALID_TRANSITION")
        msg = store.Message(store.state().next_int(), req.id, "user", user.id, body)
        store.state().messages.append(msg)
        if req.type in CARE_REQUEST_TYPES:
            if req.type == "pickup":
                from app.core.pickup_notice import READ
                req.care_detail.pop(READ, None)
            store.set_request_status(req, "received", action="message_added", actor_type="user", actor_id=user.id,
                                     care_message=True, message_id=msg.id, version=care.view(req)["version"] + 1)
            from app.mock.notes import care_changed
            care_changed(req, "care_message")
        else:
            store.add_event(req, "message_added", actor_type="user", actor_id=user.id, message_id=msg.id)
        req.updated_at = store.now()
        if req.type in ("inquiry", "complaint") and req.status == "sent_or_booked":
            req.parent_confirmed_at = None
            card = max((c for c in store.cards_of(req.id) if c.kind == "reply_draft"),
                       key=lambda c: (c.created_at, c.id), default=None)
            if card is None:
                req.assignee_id = store.homeroom_teacher(req.classroom_id)
                card = store._new_card(req, "reply_draft", req.assignee_id)
            else:
                card.draft = {**card.draft, "previous_text": card.draft.get("text", ""), "text": ""}
                card.check_result = None
                card.status = "pending" if card.assignee_id else "unassigned"
                card.closed_at = card.hold_until = None
                card.updated_at = store.now()
                card.version += 1
            store.set_request_status(req, "awaiting_review", action="returned", card=card, actor_type="user", actor_id=user.id)
        ids = ([r.id for r in day_group(req) if r.status not in ("completed", "rejected")] if all_days else [req.id]) if req.type == "pickup" else []
    if ids:
        from app.modules.requests import pickup_notice
        pickup_notice.enqueue(background_tasks, ids, mode="mock")
    return {"message": msg.__dict__ | {"sender_role": msg.sender_role}}


def choices(user, request_id, body):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        if req.type != "consultation" or req.status != "needs_info":
            raise ApiError(409, "INVALID_TRANSITION")
        card = next((c for c in reversed(store.cards_of(req.id)) if c.kind == "consult_slots"
                     and c.status in ("pending", "in_review", "unassigned")), None)
        if card is None:
            raise ApiError(409, "INVALID_TRANSITION")
        round_no = max((s.round for s in store.slots_of_request(req.id) if s.card_id == card.id), default=0)
        slots = [s for s in store.slots_of_request(req.id) if s.card_id == card.id
                 and s.status in ("proposed", "chosen_by_parent")]
        if body.ask_teacher:  # 선생님께 여쭤보기는 DB판에만 있어요
            raise ApiError(409, "INVALID_TRANSITION")
        if body.none_fit:
            for slot in slots:
                slot.status = "discarded"
            slots = store._propose_slots(card, card.assignee_id, round_no + 1, preferred_times=body.preferred_times)
            store.add_event(req, "info_requested", card=card, actor_type="user", actor_id=user.id,
                            preferred_times=body.preferred_times)
        else:
            chosen = [s for s in slots if s.id in body.slot_ids]
            if len(chosen) != len(body.slot_ids):
                store.deny(user)
            for slot in chosen:
                if store.slot_conflicts(req.org_id, slot.teacher_id, slot.room_id, slot.period, req.consult_mode):
                    raise ApiError(409, "SLOT_TAKEN")
                if slot.period["start"] <= store.now():
                    raise ApiError(409, "SLOT_PAST")
                room_free = req.consult_mode == "video"
                others = [b for b in store.state().bookings.values() if b.status == "confirmed"
                          and b.org_id == req.org_id and b.request_id != req.id]
                others += [s for s in store.state().slots.values() if s.status == "chosen_by_parent"
                           and store.state().cards[s.card_id].request_id != req.id
                           and s.chosen_at > store.now()-timedelta(hours=24)
                           and store.state().cards[s.card_id].org_id == req.org_id]
                if any((other.teacher_id == slot.teacher_id or (other.room_id == slot.room_id and not room_free
                        and (getattr(other, "mode", None) or store.consult_mode(store.state().cards[other.card_id])) != "video"))
                       and slot.period["start"] < (getattr(other, "expected_end_at", None) or other.period["end"])
                       and other.period["start"] < slot.period["end"] for other in others):
                    raise ApiError(409, "SLOT_TAKEN")
            for slot in slots:
                if slot.status == "chosen_by_parent":
                    slot.status, slot.chosen_at = "proposed", None
            for slot in chosen:
                slot.status, slot.chosen_at = "chosen_by_parent", store.now()
            slots = chosen
            store.set_request_status(req, "awaiting_review", action="checked", card=card, actor_type="user", actor_id=user.id)
        return {"slots": [{"id": s.id, "status": s.status} for s in slots], "request": request_state(req)}


def update_care(user, request_id, body, *, background_tasks=None):
    result = care.update(user, request_id, body)
    from app.modules.requests import pickup_notice
    pickup_notice.enqueue(background_tasks, [request_id], mode="mock")
    return result


def confirm(user, request_id):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        if req.type != "complaint" or req.status != "sent_or_booked":
            raise ApiError(409, "INVALID_TRANSITION")
        if req.parent_confirmed_at is None:
            req.parent_confirmed_at = req.updated_at = store.now()
            store.add_event(req, "parent_confirmed", actor_type="user", actor_id=user.id)
        return {"request": request_state(req)}


def request_state(req):
    return {"id": req.id, "status": req.status, "parent_confirmed_at": req.parent_confirmed_at}


def day_group(req):
    first = req.care_detail.get("days_from") or str(req.id)
    return sorted((r for r in store.state().requests.values() if r.requester_id == req.requester_id
                   and first in (str(r.id), r.care_detail.get("days_from"))), key=lambda r: (r.care_date, str(r.id)))


def linked(req):
    """mock엔 글을 나누는 AI가 없어 여러 날 부탁의 다른 날만 있어요."""
    rows = together(req, day_group(req), detail=lambda r: r.care_detail, day=lambda r: r.care_date) if req.type in CARE_REQUEST_TYPES else []
    return [dict(id=r.id, type=r.type, status=r.status, care_date=r.care_date, why=why, title=r.title if why == "med" else None) for r, why in rows]


def create(user, *, background_tasks=None, care_dates=(), medications=(), **values):
    first, *more = sorted(set(care_dates)) or [values.pop("care_date", None)]
    with store._lock:
        split = len(medications) > 1
        req, created = store.create_request(user, **{**values, **(medications[0] if medications else {}), "care_date": first},
                                            med_index=0 if split else None)
        for index, med in enumerate(medications or [{}]) if created else ():
            for day in (first, *more) if index else more:
                store.create_request(user, **{**values, **med, "care_date": day, "client_request_id": f"day:{req.id}:{day}:{index}",
                                              "previous_request_id": None}, days_from=req.id, med_index=index if split else None)
    if created and req.type == "pickup":
        from app.modules.requests import pickup_notice
        pickup_notice.enqueue(background_tasks, [r.id for r in day_group(req)], mode="mock")
    return {"id": req.id, "status": req.status}, created


def listing(user, status, page, size, sort, answered_by=None, classroom_id=None, type=None, *, waiting_only=False):
    if user.role != "parent":
        return staff_listing(user, status, page, size, sort, answered_by, classroom_id, type, waiting_only=waiting_only)
    with store._lock:
        store.expire()
        requests = store.requests_of(user, status)
        requests.sort(key=lambda r: getattr(r, sort.lstrip("-")), reverse=sort.startswith("-"))
        cancelled = cancellation.cancelled({r.id for r in requests})

        def item(r):
            action = None
            if r.status == "needs_info":
                action = "시간을 골라 주세요" if r.type == "consultation" else "정보를 더 알려 주세요"
            if r.type == "complaint" and r.status == "sent_or_booked" and r.parent_confirmed_at is None:
                action = "답변을 확인해 주세요"
            by_parent = r.type in CARE_REQUEST_TYPES and r.status == "rejected" and care.view(r)["cancelled_by_parent"]
            booking = (store.confirmed_booking_of(r.id)
                       or next((b for b in reversed(list(store.state().bookings.values()))
                                if b.request_id == r.id and b.status == "done"), None))
            consult_mode = None
            if r.type == "consultation":
                if booking:
                    consult_mode = booking.mode
                elif r.status == "rejected":
                    cancellations = cancellation.history(r.id)
                    last_cancelled = next((b for b in reversed(list(store.state().bookings.values()))
                                           if b.request_id == r.id and b.status == "cancelled"), None)
                    consult_mode = (cancellations[-1]["mode"] if cancellations
                                    else last_cancelled.mode if last_cancelled else r.consult_mode)
                else:
                    consult_mode = r.consult_mode
            return {"id": r.id, "type": r.type, "title": r.title, "status": r.status,
                    "resolution": resolution(r.status, by_parent, r.id in cancelled),
                    "status_label": parent_label(r.status, r.type, r.assignee_id, r.parent_confirmed_at,
                                                 cancelled_by_parent=by_parent,
                                                 consult_cancelled=r.id in cancelled, intent=r.intent,
                                                 assignee_role=owner.role if (owner := store.get_user(r.assignee_id)) else None),
                    "updated_at": r.updated_at, "created_at": r.created_at,
                    "consult_start": booking.period["start"] if booking else None,
                    "consult_mode": consult_mode,
                    "next_action": action, "hold_until": store.hold_until_of(r.id),
                    "child_id": r.child_id, "child_name": _child_name(r), "care_date": care_day(vars(r)) if r.type in CARE_REQUEST_TYPES else None,
                    "copied_from": r.care_detail.get("copied_from") if r.type in CARE_REQUEST_TYPES else None,
                    "urgent": "urgent" in (r.urgency, r.risk_level)}
        return {"items": [item(r) for r in requests[(page-1)*size:page*size]], "total": len(requests), "page": page, "size": size}


def staff_listing(user, status, page, size, sort, answered_by, classroom_id, type, *, waiting_only=False):
    from app.mock.card_views import requester_fields

    with store._lock:
        store.expire()
        if classroom_id:
            store.classroom_in_scope(user, classroom_id)
        classes = store.classroom_ids_of(user.id) if user.role == "teacher" else list(store.state().classrooms)
        # 답변 뒤 대화가 이어져도 한 번 답한 이력을 유지해요.
        agents = {e.request_id for e in store.state().events if e.org_id == user.org_id and e.action == "out_of_scope_answered"}
        staff = {e.request_id for e in store.state().events if e.org_id == user.org_id and e.to_status in ("sent_or_booked", "completed")}
        # A는 안내를 checked 이력에 남겨요. 담임이 처리할 카드가 따로 있으면 그 카드에서 찾게 두고 여기선 빼요.
        notified = ({e.request_id for e in store.state().events if e.org_id == user.org_id
                     and e.action == "checked" and "scope_notice_kind" in e.detail}
                    - {c.request_id for c in store.state().cards.values() if c.kind != "director_report"})
        # 다른 반 요청도 카드를 재배정받았으면 보여요(상세 request_in_scope와 같은 예외, 기획서 2.4).
        mine = {c.request_id for c in store.state().cards.values() if c.assignee_id == user.id}
        slots_by_card = {s.card_id for s in store.state().slots.values() if s.status == "proposed"}

        def waiting_for(req):
            in_class = user.role == "director" or req.classroom_id in classes
            open_cards = sorted(
                (c for c in store.cards_of(req.id) if c.kind != "director_report"
                 and c.status in ("pending", "in_review", "unassigned", "on_hold")
                 and (in_class or c.assignee_id == user.id)),
                key=lambda c: (c.created_at, str(c.id)), reverse=True,
            )
            card_rows = [{"card_id": c.id, "kind": c.kind, "status": c.status, "assignee_id": c.assignee_id,
                          "assignee_role": owner.role if (owner := store.get_user(c.assignee_id)) else None,
                          "has_proposed": c.id in slots_by_card} for c in open_cards]
            return waiting_state(user, req.type, req.status, card_rows, in_class=in_class)

        rows = []
        waiting_map = {}
        for req in store.state().requests.values():
            if (req.org_id != user.org_id
                    or (user.role == "teacher" and req.classroom_id not in classes and req.id not in mine)
                    or (classroom_id is not None and req.classroom_id != classroom_id)
                    or (type is not None and req.type != type) or (status is not None and req.status != status)):
                continue
            if waiting_only:
                if req.status in ("sent_or_booked", "completed", "rejected"):
                    continue
                wait_pair = waiting_for(req)
                if wait_pair[0] is None:
                    continue
                waiting_map[req.id] = wait_pair
            answer = "agent" if req.id in agents else "staff" if req.id in staff or req.status in ("sent_or_booked", "completed") else "agent" if req.id in notified else None
            if answered_by is None or answer == answered_by:
                rows.append((req, answer))
        rows.sort(key=lambda pair: (getattr(pair[0], sort.lstrip("-")), str(pair[0].id)), reverse=sort.startswith("-"))
        items = []
        cancelled = cancellation.cancelled({req.id for req, _ in rows})
        for req, answer in rows[(page-1)*size:page*size]:
            is_care = req.type in CARE_REQUEST_TYPES
            cancelled_by_parent = care.view(req)["cancelled_by_parent"] if is_care and req.status == "rejected" else False
            wait_kind, wait_card = waiting_map[req.id] if waiting_only else waiting_for(req)
            items.append({**{k: getattr(req, k) for k in ("id", "type", "title", "status", "updated_at", "classroom_id")},
                          **requester_fields(req), "answered_by": answer, "intent": request_intent(req.type, req.intent),
                          "resolution": resolution(req.status, cancelled_by_parent, req.id in cancelled),
                          "status_label": staff_label(req.status, req.type, cancelled_by_parent=cancelled_by_parent,
                                                      consult_cancelled=req.id in cancelled),
                          "next_action": ("confirm" if req.status == "received" else
                                          "complete" if req.status == "assigned" else None) if is_care else None,
                          "hold_until": store.hold_until_of(req.id), "urgent": "urgent" in (req.urgency, req.risk_level),
                          "waiting_state": wait_kind, "waiting_card_id": wait_card})
        return {"items": items, "total": len(rows), "page": page, "size": size}


def stream(user, request_id):
    from app.api.streams import stream as response
    with store._lock:
        req = store.request_in_scope(user, request_id)
        return response(req)
