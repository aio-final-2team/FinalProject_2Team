"""[제안] DB와 같은 범위·확인 규칙을 쓰는 원 일정 대역이에요. AI가 없어서 확인 전 일정은 시드에 넣어 둔 것만 있어요."""

from uuid import uuid4

from app.core import config
from app.core.errors import ApiError
from app.mock import notification_settings, store
from app.mock.records import Notification
from app.core.calendar import (check_closed_day, check_confirmed_change, check_event_change, check_replaced, confirmed_item, event_changed, items, meeting_days,
                               reminders)

READ = ("pending", "confirmed")


def record(org, document, title, date, *, user=None, **values):
    """원 일정 한 줄. 확인한 사람이 없으면 자료에서 옮긴 확인 전 일정이에요."""
    event = {"id": uuid4(), "org_id": org, "document_id": document, "title": title, "date": date, "end_date": None,
             "closed": False, "kind": "event", "occasion": uuid4(), "evidence": {}, "confirmed_by": user,
             "status": "confirmed" if user else "pending"} | values
    store.state().org_events[event["id"]] = event
    return event


def events(org, statuses=("confirmed",)):
    state, rows = store.state(), []
    for e in state.org_events.values():
        doc = state.documents.get(e["document_id"])
        if e["org_id"] == org and e["status"] in statuses and doc is not None and doc.status == "active":
            chunk = next((c for c in state.chunks.values() if c.document_id == doc.id
                          and c.chunk_index == e["evidence"].get("chunk")), None)
            rows.append(e | {"created_at": doc.created_at, "document_title": doc.display_title or doc.title, "doc_type": doc.doc_type, "source": doc.source,
                             "effective_from": doc.effective_from, "visibility": doc.visibility,
                             "location": chunk and chunk.location,
                             "classroom_ids": state.document_classrooms.get(doc.id, [])})
    return sorted(rows, key=lambda e: (e["date"], e["created_at"], str(e["id"])))


def carry_events(org, old, new, *, rooms=()):
    for event in store.state().org_events.values():
        if event["document_id"] == old and event["status"] == "confirmed" and not (event["closed"] and rooms):
            event.update(document_id=new, evidence={"carried": True})


def closed_spans(org, connection=None, *, unconfirmed=False):
    return [(e["date"], e["end_date"]) for e in events(org, READ if unconfirmed else ("confirmed",)) if e["closed"]]


def listing(user, start, end):
    with store._lock:
        return items(user, events(user.org_id, READ), start, end)


def meeting_events(user, start, end):
    with store._lock:
        return [e for e in meeting_days(user, events(user.org_id, READ))
                if e["date"] <= end and (e["end_date"] or e["date"]) >= start]


def confirm(user, body):
    from app.mock.documents import in_scope

    with store._lock:
        if in_scope(user, body["document_id"]).status != "active":
            raise ApiError(422, "VALIDATION_FAILED", "사용 중인 자료로만 확인할 수 있어요.", field="document_id")
        state = store.state()
        if state.document_classrooms.get(body["document_id"]) and body["closed"]:
            raise ApiError(422, "VALIDATION_FAILED", "쉬는 날은 원 전체 자료로만 정할 수 있어요.", field="closed")
        key = (body["document_id"], body["date"], body["title"])
        here = [e for e in state.org_events.values() if e["org_id"] == user.org_id and e["status"] != "replaced"
                and (e["document_id"], e["date"], e["title"]) == key]
        event = next((e for e in here if e["status"] == "confirmed"), None)
        old = (before := body.get("replaces")) and state.org_events.get(before["event_id"])
        old = old if old and old["org_id"] == user.org_id and old["status"] != "replaced" and (
            old["document_id"] == body["document_id"] or any(e["occasion"] == old["occasion"] for e in here)) else None
        if old:
            in_scope(user, old["document_id"])
            check_confirmed_change(user, old, body, state.document_classrooms.get(old["document_id"], []))
        done = check_replaced(before, old, event, body) if before else None
        if done:
            return confirmed_item(next(e for e in events(user.org_id) if e["id"] == done["id"]))
        check_confirmed_change(user, event, body, state.document_classrooms.get(body["document_id"], []))
        event = event or next(iter(here), None) or (old if old and old["document_id"] == body["document_id"] else None)
        check_closed_day(user, body["closed"], *(e["closed"] for e in (event, old) if e and e["status"] != "unread"))
        values = {k: body[k] for k in ("title", "date", "end_date", "closed")}
        values["kind"] = "period" if body["closed"] else body.get("kind") or (event["kind"] if event else "event")
        if event is None:
            event = record(user.org_id, body["document_id"], body["title"], body["date"], user=user.id)
        event.update(values, status="confirmed", confirmed_by=user.id, occasion=(old or event)["occasion"])
        if old and old["id"] != event["id"]:
            del state.org_events[old["id"]]
        sync_reminders(user.org_id)
        return confirmed_item(next(e for e in events(user.org_id) if e["id"] == event["id"]))


def remove(user, event_id, before=None):
    from app.mock.documents import in_scope

    with store._lock:
        event = store.state().org_events.get(event_id)
        if event is None or event["org_id"] != user.org_id or event["status"] == "replaced":
            store.deny(user)
        in_scope(user, event["document_id"])
        check_closed_day(user, event["closed"] and event["status"] != "unread")
        if event["status"] == "confirmed":
            check_event_change(user, remove=True)
        if before and any(event[key] != value for key, value in before.items()):
            raise event_changed(event)
        del store.state().org_events[event_id]
        sync_reminders(user.org_id)


def sync_reminders(org):
    if config.settings.agent_design != "a":
        return
    state, now = store.state(), store.now()
    plan = reminders(events(org, READ), store.teachers_of(org), now, lookup=notification_settings.get)
    for n in list(state.notifications.values()):
        if n.org_id == org and n.dedupe_key.startswith("calendar:"):
            if plan.pop(n.dedupe_key, None) is None and n.status == "pending":
                del state.notifications[n.id]
    for row in plan.values():
        n = Notification(id=state.next_int(), org_id=org, created_at=now, **row)
        state.notifications[n.id] = n
