"""운행·위치·도착 알림을 하나의 저장소 잠금 안에서 처리해요."""

from datetime import time

from app.core import bus as rules
from app.core.errors import ApiError
from app.mock import notifications, seed, store


def end(state, run, reason):
    if run["status"] != "running":
        return
    run.update(status="ended", ended_at=rules.now())
    state.bus_positions.pop(run["id"], None)
    state.events.append(store.Event(state.next_int(), run["org_id"], "completed",
                                    detail={"run_id": str(run["id"]), "reason": reason}))


def auto_end(org_id):
    with store._lock:
        state = store.state()
        for run in state.bus_runs.values():
            if run["org_id"] == org_id and rules.idle(run, state.bus_positions.get(run["id"], [])):
                end(state, run, "idle")


def routes(user):
    rules.operator(user)
    auto_end(user.org_id)
    state = store.state()
    runs = {r["route_id"]: rules.running(r, user) for r in state.bus_runs.values()
            if r["org_id"] == user.org_id and r["status"] == "running"}
    return {"items": [dict(r) | {"running": runs.get(r["id"])} for r in state.bus_routes.values() if r["org_id"] == user.org_id]}


def start(user, route_id, direction):
    rules.operator(user)
    auto_end(user.org_id)
    with store._lock:
        state = store.state()
        route = state.bus_routes.get(route_id)
        if not route or route["org_id"] != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        if any(r["route_id"] == route_id and r["status"] == "running" for r in state.bus_runs.values()):
            raise ApiError(409, "INVALID_TRANSITION")
        run = rules.new(user, route_id, direction)
        state.bus_runs[run["id"]] = run
        state.bus_positions[run["id"]] = []
        return rules.summary(run)


def update(user, run_id, body=None):
    rules.operator(user)
    auto_end(user.org_id)
    with store._lock:
        state = store.state()
        run = state.bus_runs.get(run_id)
        if not run or run["org_id"] != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        rules.operator(user, run)
        if body is None:
            end(state, run, "manual")
        else:
            if run["status"] != "running":
                raise ApiError(409, "INVALID_TRANSITION")
            positions = state.bus_positions[run_id]
            positions.append(body.model_dump() | {"recorded_at": rules.now()})
            stops = state.bus_routes[run["route_id"]]["stops"]
            rules.advance(run, stops, positions[-1])
            if stops and all(str(s["id"]) in run["stop_arrivals"] for s in stops):
                end(state, run, "last_stop")
            for (child_id, direction), stop_id in state.bus_stop_children.items():
                if direction != run["direction"] or stop_id not in {s["id"] for s in stops}:
                    continue
                if (run_id, child_id) in state.bus_alerts or not rules.due(run, stops, positions, stop_id):
                    continue
                state.bus_alerts.add((run_id, child_id))
                ev = store.Event(state.next_int(), user.org_id, "bus_arriving", detail={"run_id": str(run_id)})
                state.events.append(ev)
                for uid in state.children[child_id].guardian_ids:
                    recipient = state.users.get(uid)
                    if recipient and recipient.org_id == user.org_id and recipient.role == "parent" and recipient.is_active:
                        key = f"bus:{run_id}:{child_id}:{uid}"
                        notifications.create(ev, uid, "bus_arriving", dedupe_key=key)
        return rules.summary(run)


def child(user, child_id):
    auto_end(user.org_id)
    with store._lock:
        state = store.state()
        c = state.children.get(child_id)
        if c is None or c.org_id != user.org_id:
            raise ApiError(404, "NOT_FOUND")
        if user.role != "parent" or user.id not in c.guardian_ids:
            raise ApiError(403, "FORBIDDEN")
        for run in sorted(state.bus_runs.values(), key=lambda r: (r["started_at"], r["id"]), reverse=True):
            stop_id = state.bus_stop_children.get((child_id, run["direction"]))
            stops = state.bus_routes[run["route_id"]]["stops"]
            if run["org_id"] == user.org_id and run["status"] == "running" and stop_id in {s["id"] for s in stops}:
                return rules.view(run, stops, state.bus_positions[run["id"]], stop_id)
        rides = [{"route_id": r["id"], "stop_id": stop_id, "direction": direction, "weekdays": t["weekdays"],
                  "depart_at": time.fromisoformat(t["depart_at"])}
                 for (cid, direction), stop_id in state.bus_stop_children.items() if cid == child_id
                 for r in state.bus_routes.values() if stop_id in {s["id"] for s in r["stops"]}
                 for t in seed.BUS_SCHEDULES if (t["route_id"], t["direction"]) == (r["id"], direction)]
        from app.mock.calendar import closed_spans

        ride = rules.next_ride(rides, closed_spans(user.org_id))
        return rules.waiting(state.bus_routes[ride["route_id"]]["stops"] if ride else [], ride)
