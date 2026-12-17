"""[제안] DB와 같은 날짜 추출·범위 규칙을 쓰는 일정 대역이에요."""

from dataclasses import asdict

from app.mock import notification_settings, store
from app.mock.documents import chunks
from app.mock.records import Notification
from app.core.calendar import items, parsed_document, reminders


def _documents(org):
    state = store.state()
    return [asdict(d) | {"classroom_ids": state.document_classrooms.get(d.id, []),
            "is_virtual": d.source == "virtual", "chunks": [asdict(c) for c in chunks(d)]}
            for d in sorted(state.documents.values(), key=lambda d: d.id) if d.org_id == org]


def listing(user, start, end):
    with store._lock:
        return items(user, _documents(user.org_id), start, end)


def sync_reminders(org):
    state, now = store.state(), store.now()
    active = (parsed_document(d) for d in _documents(org)
              if d["status"] == "active" and d["ingest_status"] == "succeeded")
    plan = reminders(active, store.teachers_of(org), now, lookup=notification_settings.get)
    for n in list(state.notifications.values()):
        if n.org_id == org and n.dedupe_key.startswith("calendar:"):
            if plan.pop(n.dedupe_key, None) is None and n.status == "pending":
                del state.notifications[n.id]
    for row in plan.values():
        n = Notification(id=state.next_int(), org_id=org, created_at=now, **row)
        state.notifications[n.id] = n
