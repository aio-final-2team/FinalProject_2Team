"""이력별 알림 생성과 모의 발송기."""

from dataclasses import replace

from app.api.labels import parent_label
from app.core.care import unregistered_pickup_key
from app.core.constants import (CARE_REQUEST_TYPES, CARE_MESSAGE_NOTICE, CARE_UPDATED_NOTICE, DIRECTOR_NOTE_NOTICE,
                                NOTIFICATION_TITLES as TITLES, care_done_body, care_undone_body, consultation_booking_body, notification_title,
                                rejection_body, unregistered_pickup_notice_body)
from app.core.schedule import KST, deliver_after
from app.core.errors import ApiError
from app.mock import store, notification_settings
from app.mock.records import Notification
from app.mock import note_delivery



def create(ev, recipient_id, kind, body=None, subject_id=None, *, dedupe_key=None, subject_type="daily_note"):
    state = store.state()
    recipient = state.users.get(recipient_id)
    if recipient is None or recipient.org_id != ev.org_id:
        return
    key = dedupe_key or f"event:{ev.id}:{recipient_id}"
    if any(n.dedupe_key == key for n in state.notifications.values()):
        return
    req = state.requests.get(ev.request_id)
    notification = Notification(
        id=state.next_int(), org_id=ev.org_id, recipient_id=recipient_id, kind=kind,
        title=notification_title(kind, req.type if req else None, rescheduled=ev.detail.get("rescheduled", False)),
        body=body, dedupe_key=key, request_id=ev.request_id, card_id=ev.card_id,
        subject_type=subject_type if subject_id else None, subject_id=subject_id, created_at=ev.created_at,
        deliver_after=deliver_after(ev.created_at, recipient.role, req.risk_level if req else None,
                                    req.risk_category if req else None, request_type=req.type if req else None,
                                    user_id=recipient_id, lookup=notification_settings.get))
    state.notifications[notification.id] = notification


def notify_event(ev, req, card):
    if ev.detail.get("record_only"):
        return
    if ev.action == "reassigned":
        create(ev, (card or req).assignee_id, "reassigned")
        return
    if req is None:
        if card and ev.action in ("created", "drafted"):
            create(ev, card.assignee_id, "new_card")
        if ev.action == "daily_note_sent" and ev.daily_note_id:
            note = store.state().notes[ev.daily_note_id]
            for guardian in store.state().children[note.child_id].guardian_ids:
                create(ev, guardian, "note_sent", subject_id=note.id)
        if ev.action == "daily_note_corrected" and ev.daily_note_id:
            note = store.state().notes[ev.daily_note_id]
            for guardian_id in store.state().children[note.child_id].guardian_ids:
                guardian = store.state().users.get(guardian_id)
                if guardian and guardian.role == "parent" and guardian.is_active:
                    create(ev, guardian_id, "note_corrected", subject_id=note.id,
                           dedupe_key=f"daily_note_corrected:{note.id}:{note.version}:{guardian_id}")
        return
    if ev.action == "instructed" and ev.to_status is None:  # 원장이 말만 남긴 글(DB와 같아요)
        teacher = req.assignee_id if card.kind == "director_report" else card.assignee_id
        if teacher and teacher != ev.actor_id:
            create(ev, teacher, "new_card", DIRECTOR_NOTE_NOTICE)
        return
    if req.type == "consultation" and ev.action == "cancelled":
        from app.mock import consultation_cancellation

        consultation_cancellation.notify(ev, req)
        return
    if req.type == "consultation" and (
        (ev.action == "created" and card and card.kind == "consult_slots" and not card.assignee_id)
        or (ev.action == "info_requested" and "preferred_times" in ev.detail)
    ):
        create(ev, card.assignee_id or store.director_of(req.org_id),
               "parent_message" if "preferred_times" in ev.detail else "new_card",
               ev.detail.get("preferred_times"))
        return
    if req.type in CARE_REQUEST_TYPES:
        if ev.action == "cancelled":
            create(ev, req.assignee_id or store.director_of(req.org_id), "cancelled")
        elif ev.detail.get("care_decision") == "reject":
            create(ev, req.requester_id, "care_rejected", ev.detail["reason_text"])
        elif ev.detail.get("care_decision") == "undo":
            create(ev, req.requester_id, "care_undone",
                   care_undone_body(req.type, ev.detail["reason_text"],
                                    actual_time=ev.detail.get("undone_actual_time"), actual_at=ev.detail.get("undone_actual_at"), at=ev.created_at))
        elif ev.detail.get("unregistered_pickup"):
            create(ev, store.director_of(req.org_id), "care_requested",
                   unregistered_pickup_notice_body(ev.detail.get("pickup_check")),
                   dedupe_key=unregistered_pickup_key(req.id, ev.detail.get("pickup_snapshot", {})))
        elif ev.detail.get("care_message") or ev.action == "care_updated":
            create(ev, req.assignee_id or store.director_of(req.org_id), "care_requested",
                   CARE_UPDATED_NOTICE if ev.action == "care_updated" else CARE_MESSAGE_NOTICE)
        elif ev.action == "created" and ev.to_status == "received":
            create(ev, req.assignee_id or store.director_of(req.org_id), "care_requested")
        elif ev.detail.get("care_decision") in ("confirm", "complete"):
            create(ev, req.requester_id, "care_confirmed" if ev.to_status == "assigned" else "completed",
                   care_done_body(parent_label(ev.to_status, req.type, req.assignee_id),
                                  req.care_date or req.created_at.astimezone(KST).date(),
                                  ev.created_at,
                                  actual_time=ev.detail.get("actual_time"), actual_at=ev.detail.get("actual_at")))
        return
    if ev.action == "message_added":
        if req.type == "consultation" and req.status in ("needs_info", "sent_or_booked"):
            recipients = {req.assignee_id: None} if req.assignee_id else {}
        elif req.status in ("awaiting_review", "on_hold", "escalated", "needs_info"):
            recipients = {c.assignee_id: c.id for c in sorted(store.cards_of(req.id), key=lambda c: (c.created_at, c.id))
                          if c.status not in ("done", "rejected") and c.assignee_id}
        else:
            return
        if not recipients:
            recipients = {store.director_of(req.org_id): None}
        for recipient, card_id in recipients.items():
            create(replace(ev, card_id=card_id), recipient, "parent_message")
        return
    parent_kinds = {"needs_info": "needs_info", "on_hold": "on_hold", "sent_or_booked": "sent_or_booked",
                    "rejected": "rejected"}
    if ev.to_status == "completed" and req.type == "complaint":
        create(ev, req.requester_id, "completed")
    elif ev.to_status in parent_kinds:
        kind = parent_kinds[ev.to_status]
        body = parent_label(ev.to_status, req.type, req.assignee_id, req.parent_confirmed_at)
        if ev.to_status == "sent_or_booked" and req.type == "consultation":
            booking = store.confirmed_booking_of(req.id)
            if booking:
                kind = "consultation_booked"
                body = consultation_booking_body(**booking.period, mode=booking.mode)
        if ev.to_status == "on_hold":
            body += f" · 예정일 {card.hold_until}"
        if ev.action == "dismissed":
            body = rejection_body(ev.detail.get("reason_code"), ev.detail.get("reason_text"))
        create(ev, req.requester_id, kind, body)
    if ev.action == "escalated":
        if req.risk_level in ("urgent", "uncertain"):
            kind = "urgent_complaint" if req.risk_level == "urgent" else "uncertain_complaint"
            for recipient in {req.assignee_id, store.director_of(req.org_id)}:
                create(ev, recipient, kind)
        else:
            create(ev, store.director_of(req.org_id), "director_report")
    elif ev.action == "parent_confirmed":
        create(ev, req.assignee_id, "parent_confirmed")
    elif ev.action == "slot_hold_expired":
        create(ev, card.assignee_id, "slot_hold_expired")
    elif (ev.action == "risk_reclassified" and ev.from_status == "escalated"
          and ev.to_status == "awaiting_review" and req.risk_level == "normal"):
        replies = [c for c in store.cards_of(req.id) if c.kind == "reply_draft"
                   and c.status in ("pending", "in_review")]
        if replies:
            reply = max(replies, key=lambda c: (c.created_at, c.id))
            create(replace(ev, card_id=reply.id), reply.assignee_id, "new_card")
    elif ev.to_status == "awaiting_review" and ev.action != "risk_reclassified":
        automatic = ev.action == "resumed" and ev.detail.get("automatic")
        if ev.action != "resumed" or automatic:
            recipient = card.assignee_id if card else req.assignee_id
            if card and card.status == "unassigned" and recipient is None:
                recipient = store.director_of(req.org_id)
            create(ev, recipient, "hold_resumed" if automatic else "new_card")


def visible(user):
    with store._lock:
        rooms = {"all", *map(str, store.classroom_ids_of(user.id))} if user.role == "teacher" else set()
        items = [n for n in store.state().notifications.values()
                 if n.org_id == user.org_id and n.recipient_id == user.id and n.deliver_after <= store.now()
                 and (not n.dedupe_key.startswith("calendar:") or rooms.intersection(n.dedupe_key.split(":")[1].split(",")))
                 and (user.role != "teacher" or n.request_id is None
                      or (n.request_id not in store.state().requests or store.request_visible(user, store.state().requests[n.request_id])))]
        for n in items:
            if n.status == "pending":
                n.status, n.sent_at = "sent", store.now()
                note_delivery.record(n, "sent")
        return items


def read(user, notification_id):
    with store._lock:
        notification = next((n for n in visible(user) if n.id == notification_id), None)
        if notification is None:
            store.deny(user)
        notification.read_at = notification.read_at or store.now()
        return {**notification.__dict__, 'target': _target(user, notification.__dict__)}


def child_name(user, n):
    """어느 아이 소식인지. 앱 안 목록에만 쓰고 폰 푸시 글에는 넣지 않아요. 지금 볼 수 없는 요청·아이면 비워요."""
    state = store.state()
    req = state.requests.get(n.request_id) if n.request_id else None
    note = state.notes.get(n.subject_id) if n.subject_type == "daily_note" else None
    child_id = (req.child_id if req else None) or (note.child_id if note else None) or (
        n.subject_id if n.subject_type == "child" else None)
    child = state.children.get(child_id) if child_id else None
    shown = child and (store.request_visible(user, req) if req else store.child_visible(user, child))
    return child.display_name if shown else None


def listing(user, page, size, sort):
    rows = sorted(visible(user), key=lambda row: row.created_at, reverse=sort.startswith('-'))
    items = rows[(page-1)*size:page*size]
    requests = store.state().requests
    seen = {row.request_id: req for row in items
            if (req := requests.get(row.request_id)) and store.request_visible(user, req)}  # 지금 열 수 있는 요청만(DB와 같음)
    return {'items': [{**row.__dict__, 'child_name': child_name(user, row),
                       'target': _target(user, row.__dict__), 'request_type': (req := seen.get(row.request_id)) and req.type, 'request_title': req and req.title}
                      for row in items],
            'total': len(rows), 'page': page, 'size': size}


def _target(user, row):
    from functools import cache
    from uuid import UUID
    from app.core import notification_targets

    state = store.state()
    tables = dict(requests=state.requests, cards=state.cards, daily_notes=state.notes,
                  class_meetups=state.class_meetups, feed_posts=state.feed_posts, children=state.children)

    @cache
    def lookup(table, key):
        if table == 'events':
            obj = next((e for e in state.events if f'event:{e.id}:{user.id}' == key), None)
        else:
            obj = tables[table].get(UUID(str(key))) if key else None
        row = obj if isinstance(obj, dict) else vars(obj) if obj else None
        if not row or row['org_id'] != user.org_id:
            return None
        if table == 'requests' and (not store.request_visible(user, obj) or
                (user.role == 'parent' and obj.child_id and not lookup('children', obj.child_id))):
            return None
        if table == 'children' and not store.child_visible(user, obj):
            return None
        if table == 'daily_notes' and (not lookup('children', row['child_id']) or (user.role == 'parent' and row['status'] != 'sent')):
            return None
        if table == 'cards' and user.role != 'director' and row['assignee_id'] != user.id:
            req = state.requests.get(row['request_id'])
            if not req or req.classroom_id not in store.classroom_ids_of(user.id):
                return None
        if table == 'feed_posts' and (row['lane'] != 'org' or row['deleted_at'] or row['status'] != 'published'):
            return None
        return row

    children = [vars(c) for c in state.children.values() if c.org_id == user.org_id and store.child_visible(user, c)]
    return notification_targets.resolve(user, row, lookup, sorted(children, key=lambda c: c['id']))
