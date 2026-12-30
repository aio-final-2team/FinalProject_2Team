"""T46 등록 인계자 조회·재검사와 교직원 실제 확인. 요청 행 잠금으로 직렬화해요."""

from sqlalchemy import text

from app.core import scope
from app.core.care import LIST_KEYS, sort_minute, care_view, medication_actual_at, check_decision, check_parent_change, edited_title, request_intent, result_line, updated_detail, with_said_over
from app.core.constants import UNREGISTERED_PICKUP_CHECK
from app.core.db import transaction
from app.core.pickup_notice import READ, SENT_RELATION, decorate, registered_detail
from app.core.schedule import KST
from app.core.errors import ApiError
from app.core.log_policy import visible_events
from app.modules.daily_notes import audit
from app.modules.requests import ports
from app.modules.requests.events import record, set_status


def history(connection, req):
    return connection.execute(text(f"""
        SELECT e.action,e.to_status,e.detail,e.created_at,u.display_name AS actor_name
        FROM events e
        LEFT JOIN users u ON (u.id,u.org_id)=(e.actor_id,e.org_id)
        WHERE e.request_id=:id AND e.org_id=:org AND e.card_id IS NULL AND {visible_events("e")} ORDER BY e.id
    """), {"id": req["id"], "org": req["org_id"]}).mappings().all()


def _outbound_bus(connection, org_id, child_id):
    if not child_id:
        return None
    row = connection.execute(text("""
        SELECT r.name AS route_name,s.name AS stop_name
        FROM bus_stop_children a
        JOIN bus_stops s ON (s.id,s.org_id)=(a.stop_id,a.org_id)
        JOIN bus_routes r ON (r.id,r.org_id)=(s.route_id,s.org_id)
        WHERE a.org_id=:org AND a.child_id=:child AND a.direction='outbound'
        ORDER BY s.stop_order LIMIT 1
    """), {"org": org_id, "child": child_id}).mappings().one_or_none()
    return dict(row) if row else None


def view(connection, req):
    # 시드처럼 열을 거치지 않고 넣은 행은 만든 날(한국 시각)이 할 날이에요
    day = req.get("care_date")
    if day is None and not req["care_detail"].get("split_date_unclear"):
        day = req["created_at"].astimezone(KST).date() if req.get("created_at") else None
    events = history(connection, req)
    needs_bus = req["type"] == "pickup" and (
        req["care_detail"].get("pickup_method") == "bus"
        or any((e["detail"].get("pickup_snapshot") or {}).get("pickup_method") == "bus" for e in events)
    )
    outbound_bus = _outbound_bus(connection, req["org_id"], req["child_id"]) if needs_bus else None
    result = {**care_view(events, req["type"], req["care_detail"], outbound_bus=outbound_bus), "care_date": day,
              "date_unclear": bool(req["care_detail"].get("split_date_unclear") and "date" in req["care_detail"].get("care_checks", ()))}
    if req["type"] == "pickup" and req["status"] in ("received", "assigned") and result.get("pickup_method") != "bus" and result.get("pickup_guardian_id"):
        result["pickup_recheck"] = not connection.scalar(text("""SELECT EXISTS (
            SELECT 1 FROM child_guardians g JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
            WHERE g.org_id=:org AND g.child_id=:child AND g.user_id=:guardian AND u.role='parent' AND u.is_active)
        """), {"org":req["org_id"], "child":req["child_id"], "guardian":result["pickup_guardian_id"]})
    if last := result["last_word"]:
        last["body"] = connection.scalar(text("SELECT body FROM request_messages WHERE id=:id AND request_id=:rid AND org_id=:org"),
                                         {"id": last["message_id"], "rid": req["id"], "org": req["org_id"]})
        if not last["body"]:
            result["last_word"] = None
    return decorate(req["type"], req["care_detail"], result, created_at=req["created_at"], active=req["status"] in ("received", "assigned"))


def _guardians(connection, org_id, child_id):
    return [dict(row) for row in connection.execute(text("""
        SELECT u.id,u.display_name,g.relation FROM child_guardians g JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id)
        WHERE g.org_id=:org AND g.child_id=:child AND u.role='parent' AND u.is_active
        ORDER BY u.display_name,u.id
    """), {"org": org_id, "child": child_id}).mappings()]


def guardians(user, child_id):
    with transaction() as connection:
        scope.child_in_scope(user, child_id, connection=connection)
        bus = _outbound_bus(connection, user.org_id, child_id)
        return {
            "items": _guardians(connection, user.org_id, child_id),
            "outbound_bus_assigned": bus is not None,
            "outbound_bus_stop_name": bus["stop_name"] if bus else None,
        }


def validate_guardian(connection, user, child_id, guardian_id):
    guardian = next((g for g in _guardians(connection, user.org_id, child_id) if str(g["id"]) == str(guardian_id)), None)
    if guardian is None:
        raise ApiError(422, "VALIDATION_FAILED", field="pickup_guardian_id")
    return {"pickup_guardian_id": str(guardian["id"]), "pickup_name": guardian["display_name"],
            "pickup_relation": guardian["relation"]}


def decision(user, request_id, body):
    from app.modules.requests import commands

    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = ports.get_request(connection, user.org_id, request_id, lock=True)
        current = view(connection, req)
        target = check_decision(req["type"], req["status"], current, body)
        actual_at = medication_actual_at(current, body.actual_time, body.actual_date) if target and req["type"] == "medication" and body.decision == "complete" else None
        snapshot = {}
        snapshot_changed = False
        if target and req["type"] == "pickup" and body.decision == "confirm":
            before_identity = {k: current.get(k) for k in ("pickup_guardian_id", "pickup_name", "pickup_relation")}
            snapshot = dict(before_identity)
            if body.pickup_guardian_id is not None:
                snapshot = validate_guardian(connection, user, req["child_id"], body.pickup_guardian_id)
            if current.get("pickup_method") is not None:
                snapshot["pickup_method"] = current["pickup_method"]
            snapshot_changed = any(snapshot.get(k) != v for k, v in before_identity.items())
        if target:
            if snapshot_changed and READ in (req["care_detail"] or {}):
                connection.execute(text("UPDATE requests SET care_detail=care_detail-:key WHERE id=:id AND org_id=:org"),
                                   {"id": req["id"], "org": req["org_id"], "key": READ})
                req["care_detail"] = {k: v for k, v in req["care_detail"].items() if k != READ}
            previous = req["assignee_id"]
            commands.assign(connection, user.org_id, request_id, user.id)
            req["assignee_id"] = user.id
            action = {"confirm": "checked", "complete": "completed", "reject": "dismissed", "undo": "checked"}[body.decision]
            event = set_status(connection, req, target, action=action,
                       actor_type="user", actor_id=user.id, care_decision=body.decision,
                       version=current["version"], pickup_snapshot=snapshot,
                       **({"pickup_check": body.pickup_check} if body.pickup_check else {}),
                       **({"bus_check": True} if body.bus_check else {}),
                       **audit.completion(req, current, body, actual_at=actual_at),
                       **({"reason_text": body.reason_text.strip()} if body.decision in ("reject", "undo") else {}),
                       **({"actual_time": body.actual_time, "actual_at": actual_at} if actual_at else {}),
                       **({"undone_actual_time": current["actual_time"], "undone_actual_at": current.get("actual_at")} if body.decision == "undo" and current.get("actual_time") else {}),
                       **({"result_line": result_line(req["type"], body.result_line, actual_time=body.actual_time, actual_at=actual_at)}
                          if body.decision == "complete" else {}))
            if body.decision == "undo":  # 다시 열린 일이에요
                connection.execute(text("UPDATE requests SET closed_at=NULL WHERE id=:id AND org_id=:org"),
                                   {"id": req["id"], "org": req["org_id"]})
            if body.decision == "confirm" and current["unregistered_pickup"]:
                record(connection, req, "checked", actor_type="user", actor_id=user.id,
                       unregistered_pickup=True, label=UNREGISTERED_PICKUP_CHECK, version=current["version"],
                       pickup_snapshot=snapshot,
                       **({"pickup_check": body.pickup_check} if body.pickup_check else {}))
            if body.decision in ("reject", "complete", "undo"):
                from app.modules.daily_notes.notes import care_changed
                care_changed(connection, req, "undone" if body.decision == "undo" else target)
            _tell_teacher(connection, req, previous, user, event)
        return {"request": {"id": req["id"], "status": req["status"]}, "care": view(connection, req)}


def _tell_teacher(connection, req, previous, user, event):
    """담임이 아닌 사람(원장)이 처리하면 원래 담당 교사(없으면 담임)가 같은 일을 또 하지 않게 바로 알려요."""
    from app.modules.notifications.notifications import enqueue
    from app.modules.requests import commands

    teacher = previous if previous and connection.scalar(text(
        "SELECT role='teacher' AND is_active FROM users WHERE id=:id AND org_id=:org"),
        {"id": previous, "org": req["org_id"]}) else commands.homeroom_teacher(connection, req)
    if teacher and teacher != user.id:
        enqueue(connection, event, req, teacher, "care_handled")


def cancel(user, request_id):
    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = ports.get_request(connection, user.org_id, request_id, lock=True)
        current = view(connection, req)
        check_parent_change(req["type"], req["status"], current)
        set_status(connection, req, "rejected", action="cancelled", actor_type="user", actor_id=user.id,
                   cancelled_by_parent=True, version=current["version"])
        from app.modules.daily_notes.notes import care_changed
        care_changed(connection, req, "rejected")
        return {"request": {"id": req["id"], "status": req["status"]}, "care": view(connection, req)}


def update(user, request_id, body):
    from app.modules.requests import commands

    with transaction() as connection:
        scope.request_in_scope(user, request_id, connection=connection)
        req = ports.get_request(connection, user.org_id, request_id, lock=True)
        current = view(connection, req)
        check_parent_change(req["type"], req["status"], current, body.version)
        detail, fields = updated_detail(req["type"], req["care_detail"], body)
        if req["type"] == "pickup" and detail.get("pickup_guardian_id"):
            if "pickup_guardian_id" in fields:
                detail.pop(SENT_RELATION, None)
            detail = registered_detail(detail, validate_guardian(connection, user, req["child_id"], detail["pickup_guardian_id"]), relation_sent="pickup_relation" in fields)
        if "pickup_guardian_id" in fields and not detail.get("pickup_guardian_id"):
            detail.pop(SENT_RELATION, None)
        if req["type"] == "pickup" and (set(fields) - {"pickup_time"}):
            detail.pop(READ, None)
        if getattr(body, "pickup_method", None) == "bus":
            detail.pop(SENT_RELATION, None)
        identity = {k: v for k, v in detail.items() if k != "pickup_time"}
        changed_pickup = req["type"] == "pickup" and detail.get("pickup_method") != "bus" and not detail.get("pickup_guardian_id") and any(
            v != req["care_detail"].get(k) for k, v in identity.items())
        moved = body.care_date is not None and body.care_date != current["care_date"]
        if moved:
            if not commands.valid_care_date(body.care_date, commands.sent_date(connection)) or any(
                    r["care_date"] == body.care_date and r["status"] != "rejected" and r["care_detail"].get("med_index") == req["care_detail"].get("med_index")
                    for r in commands.day_group(connection, req)):
                raise ApiError(422, "VALIDATION_FAILED", field="care_date")  # 같은 부탁이 이미 있는 날로 옮기면 약이 두 번 가요
            commands.set_care_date(connection, user.org_id, request_id, body.care_date)
            req["care_date"] = body.care_date
        commands.update_care(connection, user.org_id, request_id, current["version"],
                             {"care_detail": with_said_over(req["type"], detail, req["care_detail"], current["last_word"]), "title": edited_title(req["type"], detail, req["title"])})
        set_status(connection, req, "received", action="care_updated", actor_type="user", actor_id=user.id,
                   fields=fields, version=current["version"] + 1)
        if changed_pickup:
            record(connection, req, "checked", actor_type="user", actor_id=user.id,
                   unregistered_pickup=True, label=UNREGISTERED_PICKUP_CHECK,
                   version=current["version"] + 1, pickup_snapshot=identity)
        from app.modules.daily_notes.notes import care_changed
        care_changed(connection, req, "received" if moved else "care_updated")  # 날이 바뀌면 그날 알림장에 줄을 새로 넣어요
        return {"request": {"id": req["id"], "status": req["status"]}, "care": view(connection, req)}


def listing(user, classroom_id, status, page, size, sort):
    from app.api.labels import resolution, staff_label

    with transaction() as connection:
        if classroom_id:
            scope.classroom_in_scope(user, classroom_id, connection=connection)
        rows = connection.execute(text("""
            SELECT r.*,c.display_name AS child_name FROM requests r
            JOIN children c ON (c.id,c.org_id)=(r.child_id,r.org_id)
            WHERE r.org_id=:org AND r.type IN ('medication','pickup')
              AND (CAST(:class AS uuid) IS NULL OR r.classroom_id=CAST(:class AS uuid))
              AND (CAST(:status AS text) IS NULL OR r.status=:status)
              AND (:director OR EXISTS (SELECT 1 FROM classroom_staff s
                WHERE s.org_id=r.org_id AND s.classroom_id=r.classroom_id AND s.user_id=:user
                  AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
                  AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)))
            ORDER BY r.created_at DESC,r.id DESC
        """), {"org": user.org_id, "class": classroom_id, "status": status,
               "user": user.id, "director": user.role == "director"}).mappings().all()
        rows = sorted(rows, key=lambda r: (r[sort.lstrip("-")], str(r["id"])), reverse=sort.startswith("-"))
        return {"items": [{**{k: r[k] for k in ("id", "type", "title", "status", "created_at", "updated_at", "child_id", "child_name")},
                           "status_label": staff_label(r["status"], r["type"],
                                                       cancelled_by_parent=current["cancelled_by_parent"]),
                           "resolution": resolution(r["status"], current["cancelled_by_parent"], False),
                           **{k: v for k, v in current.items()
                              if k in LIST_KEYS},
                           # care_date는 옛 목록 계약의 분류 날짜다. 실제 날을 모르면 date_unclear로 알리고 상세 날짜는 비워 둔다.
                           "care_date": current["care_date"] or r["created_at"].astimezone(KST).date(),
                           "sort_minute": sort_minute(current.get("pickup_time" if r["type"] == "pickup" else "medication_time")),
                           "intent": request_intent(r["type"], r["intent"]),
                           "next_action": "confirm" if r["status"] == "received" else "complete" if r["status"] == "assigned" else None}
                          for r in rows[(page-1)*size:page*size] for current in (view(connection, r),)],
                "total": len(rows), "page": page, "size": size}
