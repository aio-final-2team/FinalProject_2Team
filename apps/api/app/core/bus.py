"""운행 중 위치를 받으면 정류장 순서대로 남은 거리와 도착 시각을 계산해요."""

from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt
from uuid import uuid4

from app.core.errors import ApiError
from app.core.schedule import KST

DEFAULT_SPEED = 18 / 3.6
STOP_SECONDS = 30
ARRIVAL_METERS = 50
BUS_IDLE_END_MINUTES = 10


def now():
    return datetime.now(KST)


def distance(a, b):
    lat1, lat2 = radians(a["latitude"]), radians(b["latitude"])
    dlat, dlon = lat2 - lat1, radians(b["longitude"] - a["longitude"])
    return 6371000 * 2 * asin(sqrt(min(1, sin(dlat / 2)**2 + cos(lat1) * cos(lat2) * sin(dlon / 2)**2)))


def ordered(stops, direction):
    return sorted(stops, key=lambda s: s["stop_order"], reverse=direction == "outbound")


def new(user, route_id, direction):
    return {"id": uuid4(), "org_id": user.org_id, "route_id": route_id, "direction": direction,
            "status": "running", "started_at": now(), "ended_at": None, "teacher_id": user.id,
            "stop_arrivals": {}}


def operator(user, run=None):
    if user.role not in ("teacher", "director") or (run and run["teacher_id"] != user.id):
        raise ApiError(403, "FORBIDDEN")


def advance(run, stops, position):
    for stop in ordered(stops, run["direction"]):
        if str(stop["id"]) in run["stop_arrivals"]:
            continue
        if distance(position, stop) > ARRIVAL_METERS:
            break
        run["stop_arrivals"][str(stop["id"])] = position["recorded_at"].isoformat()


def idle(run, positions):
    latest = positions[-1]["recorded_at"] if positions else run["started_at"]
    return run["status"] == "running" and now() - latest >= timedelta(minutes=BUS_IDLE_END_MINUTES)


def view(run, stops, positions, stop_id):
    if run is None or run["status"] != "running":
        return {"running": False}
    latest = positions[-1] if positions else None
    pending = [s for s in ordered(stops, run["direction"]) if str(s["id"]) not in run["stop_arrivals"]]
    remaining = next((i + 1 for i, s in enumerate(pending) if s["id"] == stop_id), 0)
    eta = run["stop_arrivals"].get(str(stop_id))
    if latest and remaining:
        recent = positions[-5:]
        seconds = (recent[-1]["recorded_at"] - recent[0]["recorded_at"]).total_seconds()
        speed = sum(distance(a, b) for a, b in zip(recent, recent[1:])) / seconds if seconds > 0 else 0
        speed = speed if 1 <= speed <= 100 / 3.6 else DEFAULT_SPEED
        path = [latest, *pending[:remaining]]
        travel = sum(distance(a, b) for a, b in zip(path, path[1:])) / speed + remaining * STOP_SECONDS
        eta = latest["recorded_at"] + timedelta(seconds=travel)
    stale = latest and now() - latest["recorded_at"] > timedelta(minutes=3)
    return {"running": True, "remaining_stop_count": remaining, "estimated_arrival_at": eta,
            "last_position_at": latest["recorded_at"] if latest else None,
            "status": "stale" if stale else "awaiting_position" if latest is None else "arrived" if not remaining else "running"}


def due(run, stops, positions, stop_id):
    result = view(run, stops, positions, stop_id)
    eta = result.get("estimated_arrival_at")
    if isinstance(eta, str):
        eta = datetime.fromisoformat(eta)
    return (result.get("status") in ("running", "arrived") and eta is not None
            and (eta - now()).total_seconds() <= 300)


def summary(run):
    return {k: run[k] for k in ("id", "route_id", "direction", "status", "started_at", "ended_at", "stop_arrivals")}


def running(run, user):
    """같은 원 교직원 누구나 지금 운행을 보고, 시작한 사람은 다른 기기에서도 이어서 운행해요."""
    return summary(run) | {"mine": run["teacher_id"] == user.id}
