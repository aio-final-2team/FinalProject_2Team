"""[제안] DB와 같은 날짜 추출·범위 규칙을 쓰는 일정 대역이에요."""

from dataclasses import asdict
from uuid import uuid4

from app.core.errors import ApiError
from app.mock import notification_settings, store
from app.mock.documents import chunks
from app.mock.records import Notification
from app.core.calendar import (carried, check_closed_day, check_replaced, confirmed_item, event_changed, items,
                               parsed_document, reminders)


def _documents(org):
    state = store.state()
    return [asdict(d) | {"classroom_ids": state.document_classrooms.get(d.id, []),
            "is_virtual": d.source == "virtual", "chunks": [asdict(c) for c in chunks(d)]}
            for d in sorted(state.documents.values(), key=lambda d: d.id) if d.org_id == org]


def events(org):
    state = store.state()
    rows = []
    for e in state.org_events.values():
        doc = state.documents.get(e["document_id"])
        if e["org_id"] == org and doc is not None and doc.status == "active":
            rows.append(e | {"document_title": doc.title, "doc_type": doc.doc_type,
                             "effective_from": doc.effective_from, "visibility": doc.visibility,
                             "classroom_ids": state.document_classrooms.get(doc.id, [])})
    return sorted(rows, key=lambda e: (e["date"], str(e["id"])))


def carry_events(org, old, new):
    state = store.state()
    parsed = parsed_document(next(d for d in _documents(org) if d["id"] == new))
    for event in carried([e for e in state.org_events.values() if e["document_id"] == old], parsed):
        event["document_id"] = new


def closed_spans(org, connection=None):
    return [(e["date"], e["end_date"]) for e in events(org) if e["closed"]]


def listing(user, start, end):
    with store._lock:
        return items(user, _documents(user.org_id), start, end, events(user.org_id))


def confirm(user, body):
    from app.mock.documents import in_scope

    with store._lock:
        if in_scope(user, body["document_id"]).status != "active":
            raise ApiError(422, "VALIDATION_FAILED", "사용 중인 자료로만 확인할 수 있어요.", field="document_id")
        state = store.state()
        if state.document_classrooms.get(body["document_id"]) and body["closed"]:
            raise ApiError(422, "VALIDATION_FAILED", "쉬는 날은 원 전체 자료로만 정할 수 있어요.", field="closed")
        key = (body["document_id"], body["date"], body["title"])
        event = next((e for e in state.org_events.values() if e["org_id"] == user.org_id
                      and (e["document_id"], e["date"], e["title"]) == key), None)
        old = (before := body.get("replaces")) and state.org_events.get(before["event_id"])
        old = old if old and old["org_id"] == user.org_id else None
        done = check_replaced(before, old, event, body) if before else None
        if done:
            return confirmed_item(next(e for e in events(user.org_id) if e["id"] == done["id"]))
        check_closed_day(user, body["closed"], bool(event and event["closed"]), bool(old and old["closed"]))
        if event is None:
            event = {"id": uuid4(), "org_id": user.org_id, **{k: body[k] for k in ("document_id", "title", "date")}}
            state.org_events[event["id"]] = event
        event.update(end_date=body["end_date"], closed=body["closed"], confirmed_by=user.id)
        if old and old["id"] != event["id"]:
            del state.org_events[old["id"]]
        return confirmed_item(next(e for e in events(user.org_id) if e["id"] == event["id"]))


def remove(user, event_id, before=None):
    from app.mock.documents import in_scope

    with store._lock:
        event = store.state().org_events.get(event_id)
        if event is None or event["org_id"] != user.org_id:
            store.deny(user)
        in_scope(user, event["document_id"])
        check_closed_day(user, event["closed"])
        if before and any(event[key] != value for key, value in before.items()):
            raise event_changed(event)
        del store.state().org_events[event_id]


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
