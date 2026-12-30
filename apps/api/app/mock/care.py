"""투약·귀가 요청의 사람이 확인하는 경로(T46 팀 확인 전 초안)."""

from uuid import UUID

from app.core.pickup_notice import READ, SENT_RELATION, decorate, registered_detail
from app.core.schedule import KST
from app.core.care import LIST_KEYS, sort_minute, care_view, medication_actual_at, check_decision, check_parent_change, edited_title, request_intent, result_line, updated_detail, with_said_over
from app.core.constants import CARE_REQUEST_TYPES, UNREGISTERED_PICKUP_CHECK
from app.core.errors import ApiError
from app.mock import seed, store


def _outbound_bus(org_id, child_id):
    if not child_id:
        return None
    state = store.state()
    stop_id = state.bus_stop_children.get((child_id, "outbound"))
    if stop_id is None:
        return None
    for route in state.bus_routes.values():
        if route["org_id"] != org_id:
            continue
        stop = next((s for s in route["stops"] if s["id"] == stop_id), None)
        if stop is not None:
            return {"route_name": route["name"], "stop_name": stop["name"]}
    return None


def view(req):
    users = store.state().users
    events = [{**e.__dict__, "actor_name": users[e.actor_id].display_name if e.actor_id in users else None}
              for e in store.events_of(req.id)]
    needs_bus = req.type == "pickup" and (
        req.care_detail.get("pickup_method") == "bus"
        or any((e["detail"].get("pickup_snapshot") or {}).get("pickup_method") == "bus" for e in events)
    )
    outbound_bus = _outbound_bus(req.org_id, req.child_id) if needs_bus else None
    result = {**care_view(events, req.type, req.care_detail, outbound_bus=outbound_bus),
              "care_date": req.care_date if req.care_detail.get("split_date_unclear") else req.care_date or req.created_at.astimezone(KST).date()}
    result["date_unclear"] = bool(req.care_detail.get("split_date_unclear") and "date" in req.care_detail.get("care_checks", ()))
    if req.type == "pickup" and req.status in ("received", "assigned") and result.get("pickup_method") != "bus" and result.get("pickup_guardian_id"):
        person = next((u for u in users.values() if str(u.id) == str(result["pickup_guardian_id"])), None)
        child = store.state().children.get(req.child_id)
        result["pickup_recheck"] = not (person and person.is_active and person.role == "parent" and person.org_id == req.org_id
                                          and child and person.id in child.guardian_ids)
    if last := result["last_word"]:
        last["body"] = next(m.body for m in store.state().messages if m.id == last["message_id"])
    return decorate(req.type, req.care_detail, result, created_at=req.created_at, active=req.status in ("received", "assigned"))


def relation_of(child_id, guardian_id):
    key = (child_id, guardian_id)
    return store.state().guardian_relations.get(key) or seed.GUARDIAN_RELATIONS.get(key, "other")


def guardians(user, child_id):
    child = store.state().children.get(child_id)
    if child is None or child.org_id != user.org_id:
        store.deny(user)
    if user.role == "parent":
        if user.id not in child.guardian_ids:
            store.deny(user)
    else:
        store.classroom_in_scope(user, child.classroom_id)
    bus = _outbound_bus(user.org_id, child_id)
    return {"items": sorted([{"id": u.id, "display_name": u.display_name,
                              "relation": relation_of(child_id, u.id)}
                             for u in store.state().users.values() if u.id in child.guardian_ids
                             and u.org_id == child.org_id and u.is_active and u.role == "parent"],
                            key=lambda u: (u["display_name"], str(u["id"]))),
            "outbound_bus_assigned": bus is not None,
            "outbound_bus_stop_name": bus["stop_name"] if bus else None}


def validate_guardian(user, child_id, guardian_id):
    if str(guardian_id) not in {str(g["id"]) for g in guardians(user, child_id)["items"]}:
        raise ApiError(422, "VALIDATION_FAILED", field="pickup_guardian_id")
    guardian = store.state().users[guardian_id]
    return {"pickup_guardian_id": str(guardian_id), "pickup_name": guardian.display_name,
            "pickup_relation": relation_of(child_id, guardian_id)}


def decision(user, request_id, body):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        current = view(req)
        target = check_decision(req.type, req.status, current, body)
        actual_at = medication_actual_at(current, body.actual_time, body.actual_date) if target and req.type == "medication" and body.decision == "complete" else None
        snapshot = {}
        snapshot_changed = False
        if target and req.type == "pickup" and body.decision == "confirm":
            before_identity = {k: current.get(k) for k in ("pickup_guardian_id", "pickup_name", "pickup_relation")}
            snapshot = dict(before_identity)
            if body.pickup_guardian_id is not None:
                snapshot = validate_guardian(user, req.child_id, body.pickup_guardian_id)
            if current.get("pickup_method") is not None:
                snapshot["pickup_method"] = current["pickup_method"]
            snapshot_changed = any(snapshot.get(k) != v for k, v in before_identity.items())
        if target:
            if snapshot_changed:
                req.care_detail.pop(READ, None)
            req.assignee_id = user.id
            action = {"confirm": "checked", "complete": "completed", "reject": "dismissed", "undo": "checked"}[body.decision]
            store.set_request_status(req, target, action=action,
                                     actor_type="user", actor_id=user.id, care_decision=body.decision,
                                     version=current["version"], pickup_snapshot=snapshot,
                                     **({"pickup_check": body.pickup_check} if body.pickup_check else {}),
                       **({"bus_check": True} if body.bus_check else {}),
                                     **({"reason_text": body.reason_text.strip()} if body.decision in ("reject", "undo") else {}),
                                     **({"actual_time": body.actual_time, "actual_at": actual_at} if actual_at else {}),
                                     **({"undone_actual_time": current["actual_time"], "undone_actual_at": current.get("actual_at")} if body.decision == "undo" and current.get("actual_time") else {}),
                                     **({"result_line": result_line(req.type, body.result_line, actual_time=body.actual_time, actual_at=actual_at)}
                                        if body.decision == "complete" else {}))
            if body.decision == "confirm" and current["unregistered_pickup"]:
                store.add_event(req, "checked", actor_type="user", actor_id=user.id,
                                unregistered_pickup=True, label=UNREGISTERED_PICKUP_CHECK, version=current["version"],
                                pickup_snapshot=snapshot,
                                **({"pickup_check": body.pickup_check} if body.pickup_check else {}))
            if body.decision == "undo":
                req.closed_at = None
            if body.decision in ("reject", "complete", "undo"):
                from app.mock.notes import care_changed
                care_changed(req, "undone" if body.decision == "undo" else target)
        return {"request": {"id": req.id, "status": req.status}, "care": view(req)}


def cancel(user, request_id):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        current = view(req)
        check_parent_change(req.type, req.status, current)
        store.set_request_status(req, "rejected", action="cancelled", actor_type="user", actor_id=user.id,
                                 cancelled_by_parent=True, version=current["version"])
        from app.mock.notes import care_changed
        care_changed(req, "rejected")
        return {"request": {"id": req.id, "status": req.status}, "care": view(req)}


def update(user, request_id, body):
    with store._lock:
        req = store.request_in_scope(user, request_id)
        current = view(req)
        check_parent_change(req.type, req.status, current, body.version)
        if body.care_date is not None and body.care_date != current["care_date"]:
            from app.mock.request_actions import day_group
            if not 0 <= (body.care_date - store.now().astimezone(KST).date()).days <= 31 or any(
                    r.care_date == body.care_date and r.status != "rejected"
                    and r.care_detail.get("med_index") == req.care_detail.get("med_index") for r in day_group(req)):
                raise ApiError(422, "VALIDATION_FAILED", field="care_date")
        detail, fields = updated_detail(req.type, req.care_detail, body)
        if req.type == "pickup" and detail.get("pickup_guardian_id"):
            if "pickup_guardian_id" in fields:
                detail.pop(SENT_RELATION, None)
            detail = registered_detail(detail, validate_guardian(user, req.child_id, UUID(detail["pickup_guardian_id"])), relation_sent="pickup_relation" in fields)
        if "pickup_guardian_id" in fields and not detail.get("pickup_guardian_id"):
            detail.pop(SENT_RELATION, None)
        if req.type == "pickup" and (set(fields) - {"pickup_time"}):
            detail.pop(READ, None)
        if getattr(body, "pickup_method", None) == "bus":
            detail.pop(SENT_RELATION, None)
        identity = {k: v for k, v in detail.items() if k != "pickup_time"}
        changed_pickup = req.type == "pickup" and detail.get("pickup_method") != "bus" and not detail.get("pickup_guardian_id") and any(
            v != req.care_detail.get(k) for k, v in identity.items())
        req.care_detail = with_said_over(req.type, detail, req.care_detail, current["last_word"])
        req.care_date = body.care_date or req.care_date
        req.title = edited_title(req.type, detail, req.title)
        req.missing_fields = care_view([], req.type, detail)["missing_fields"]
        store.set_request_status(req, "received", action="care_updated", actor_type="user", actor_id=user.id,
                                 fields=fields, version=current["version"] + 1)
        if changed_pickup:
            store.add_event(req, "checked", actor_type="user", actor_id=user.id,
                            unregistered_pickup=True, label=UNREGISTERED_PICKUP_CHECK,
                            version=current["version"] + 1, pickup_snapshot=identity)
        from app.mock.notes import care_changed
        care_changed(req, "care_updated")
        return {"request": {"id": req.id, "status": req.status}, "care": view(req)}


def listing(user, classroom_id, status, page, size, sort):
    with store._lock:
        if classroom_id:
            store.classroom_in_scope(user, classroom_id)
        classes = store.classroom_ids_of(user.id) if user.role == "teacher" else list(store.state().classrooms)
        rows = [r for r in store.state().requests.values() if r.org_id == user.org_id
                and r.classroom_id in classes and r.type in CARE_REQUEST_TYPES
                and (classroom_id is None or r.classroom_id == classroom_id)
                and (status is None or r.status == status)]
        from app.api.labels import resolution, staff_label
        rows.sort(key=lambda r: (getattr(r, sort.lstrip("-")), str(r.id)), reverse=sort.startswith("-"))
        return {"items": [{"id": r.id, "type": r.type, "title": r.title, "status": r.status,
                           "child_id": r.child_id, "child_name": store.state().children[r.child_id].display_name,
                           "status_label": staff_label(r.status, r.type,
                                                       cancelled_by_parent=current["cancelled_by_parent"]),
                           "resolution": resolution(r.status, current["cancelled_by_parent"], False), "created_at": r.created_at, "updated_at": r.updated_at,
                           **{k: v for k, v in current.items()
                              if k in LIST_KEYS},
                           "care_date": current["care_date"] or r.created_at.astimezone(KST).date(),
                           "sort_minute": sort_minute(current.get("pickup_time" if r.type == "pickup" else "medication_time")),
                           "intent": request_intent(r.type, r.intent),
                           "next_action": "confirm" if r.status == "received" else "complete" if r.status == "assigned" else None}
                          for r in rows[(page-1)*size:page*size] for current in (view(r),)],
                "total": len(rows), "page": page, "size": size}
