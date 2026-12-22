"""모의 발송도 원래 알림을 재사용하고 보호자 목록에 노출될 때 한 번만 기록한다."""

from app.core.errors import ApiError
from app.mock import store
from app.modules.notifications import guardian_delivery


def record(n, outcome, actor_id=None):
    recipient = store.state().users.get(n.recipient_id)
    if not recipient or recipient.role != "parent":
        return
    previous = next((e.detail["retries"] for e in reversed(store.state().events)
                     if e.detail.get("tool") == "guardian_delivery" and e.detail["target_id"] == n.id
                     and e.detail["outcome"] == "requeued"), 0)
    data = guardian_delivery.detail(vars(n), outcome, int(outcome == "sent"), previous=previous)
    store.add_event(None, "tool_called", org_id=n.org_id, actor_id=actor_id, **data,
                    actor_type="user" if actor_id else "system",
                    from_status="failed" if actor_id else "pending", to_status=n.status,
                    daily_note_id=n.subject_id if n.subject_type == "daily_note" else None)


def _targets(user, input_id):
    from app.mock.notes import input_in_scope

    entry = input_in_scope(user, input_id)
    if entry.started_design != "a":
        raise ApiError(404, "NOT_FOUND")
    state = store.state()
    for n in state.notifications.values():
        if n.org_id != user.org_id or n.subject_type != "daily_note" or n.sent_at is not None:
            continue
        note = state.notes.get(n.subject_id)
        if not note or note.org_id != user.org_id or note.input_id != input_id or note.status != "sent":
            continue
        child = state.children.get(note.child_id)
        guardian = state.users.get(n.recipient_id)
        if (not child or child.org_id != user.org_id or child.classroom_id != entry.classroom_id
                or n.recipient_id not in child.guardian_ids or not guardian
                or guardian.org_id != user.org_id or guardian.role != "parent"):
            continue
        if note.corrected_at is None:
            if n.kind == "note_sent":
                yield n, guardian.is_active
        elif (n.kind == "note_corrected"
              and n.dedupe_key == f"daily_note_corrected:{note.id}:{note.version}:{n.recipient_id}"):
            yield n, guardian.is_active


def status(user, input_id):
    with store._lock:
        return guardian_delivery.counts([dict(recipient_id=n.recipient_id, status=n.status, is_active=active)
                                         for n, active in _targets(user, input_id)])


def retry(user, input_id):
    with store._lock:
        recipients = set()
        for n, active in _targets(user, input_id):
            if active and n.status == "failed":
                n.status = "pending"
                record(n, "requeued", user.id)
                recipients.add(n.recipient_id)
        return {"requeued_count": len(recipients)}
