"""운행 중 위치를 받으면 정류장 순서대로 남은 거리와 도착 시각을 계산해요."""

from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt
from uuid import uuid4

from app.core.config import settings
from app.core.errors import ApiError
from app.core.schedule import KST, closed_on

DEFAULT_SPEED = 18 / 3.6
STOP_SECONDS = 30
ARRIVAL_METERS = 50
BUS_IDLE_END_MINUTES = 10
# 시간표 시각에서 이만큼 지나도록 서버가 꺼져 있었으면 그날 그 운행은 띄우지 않아요. 10분 넘게 위치가 없던
# 운행을 끝내는 규칙과 같은 길이라, 늦게 띄웠다가 바로 끊긴 운행으로 끝나는 일이 없어요.
BUS_LATE_START_MINUTES = BUS_IDLE_END_MINUTES
# 줄 위 자리는 다음 정류장에 도착 표시가 나기 전까지 그 정류장을 넘지 않아요.
BEFORE_STOP = 0.99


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
            "stop_arrivals": {}, "progress": None}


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
    run["progress"] = max(run.get("progress") or 0, located(run, ordered(stops, run["direction"]), position))


def located(run, path, position):
    """도착한 마지막 정류장 번호(0부터)에 다음 정류장까지 간 몫을 더해요. 1.4 = 둘째와 셋째 사이 40%."""
    done = sum(str(s["id"]) in run["stop_arrivals"] for s in path)
    if done in (0, len(path)):
        return float(max(done - 1, 0))
    a, b = path[done - 1], path[done]
    # 두 정류장을 잇는 선에 비춘 몫이에요. 지난 정류장 뒤쪽 위치는 0, 다음 정류장 너머는 도착 표시 전까지 BEFORE_STOP.
    scale = cos(radians(a["latitude"]))
    ab = (b["latitude"] - a["latitude"], (b["longitude"] - a["longitude"]) * scale)
    ap = (position["latitude"] - a["latitude"], (position["longitude"] - a["longitude"]) * scale)
    length = ab[0] ** 2 + ab[1] ** 2
    share = (ap[0] * ab[0] + ap[1] * ab[1]) / length if length else 0
    return done - 1 + min(max(share, 0), BEFORE_STOP)


def moment(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def etas(run, path, positions):
    """정류장마다 도착했으면 도착 시각, 아니면 최근 위치·속도로 잰 예정 시각이에요. 위치가 없으면 None."""
    latest = positions[-1] if positions else None
    speed = DEFAULT_SPEED
    if latest:
        recent = positions[-5:]
        seconds = (recent[-1]["recorded_at"] - recent[0]["recorded_at"]).total_seconds()
        measured = sum(distance(a, b) for a, b in zip(recent, recent[1:])) / seconds if seconds > 0 else 0
        speed = measured if 1 <= measured <= 100 / 3.6 else DEFAULT_SPEED
    result, travel, previous = {}, 0, latest
    for stop in path:
        key = str(stop["id"])
        if key in run["stop_arrivals"]:
            result[key] = moment(run["stop_arrivals"][key])
        elif latest:
            travel += distance(previous, stop) / speed + STOP_SECONDS
            previous, result[key] = stop, latest["recorded_at"] + timedelta(seconds=travel)
        else:
            result[key] = None
    return result


def simulated(run, stops, since, until):
    """모의 운행이 since 뒤 until까지 닿은 정류장과 until의 자리를 차례로 줘요. 주기가 빠져도 정류장을 건너뛰지 않아요.
    예정 시각 계산과 같은 속도로 쉬지 않고 달려서, 최근 위치로 잰 속도가 흔들리지 않아요."""
    path, points, arrive = ordered(stops, run["direction"]), [], run["started_at"]
    point = lambda stop: {k: stop[k] for k in ("latitude", "longitude")}
    for before, stop in zip([None, *path], path):
        leave = arrive
        if before:
            arrive = leave + timedelta(seconds=distance(before, stop) / DEFAULT_SPEED)
            if until < arrive:
                if since is None or until > since:
                    share = (until - leave) / (arrive - leave)
                    points.append(({k: before[k] + (stop[k] - before[k]) * share for k in point(stop)}, until))
                return points
        if since is None or arrive > since:
            points.append((point(stop), arrive))
    return points


def idle(run, positions):
    latest = positions[-1]["recorded_at"] if positions else run["started_at"]
    return run["status"] == "running" and now() - latest >= timedelta(minutes=BUS_IDLE_END_MINUTES)


def view(run, stops, positions, stop_id):
    if run is None or run["status"] != "running":
        return {"running": False}
    latest = positions[-1] if positions else None
    path = ordered(stops, run["direction"])
    pending = [s for s in path if str(s["id"]) not in run["stop_arrivals"]]
    remaining = next((i + 1 for i, s in enumerate(pending) if s["id"] == stop_id), 0)
    times = etas(run, path, positions)
    stale = latest and now() - latest["recorded_at"] > timedelta(minutes=3)
    # 보호자에게는 정류장 이름과 시각만 줘요. 좌표·정류장 ID·누가 어디서 타는지는 넣지 않아요.
    line = [{"name": s["name"], "arrived_at": moment(run["stop_arrivals"].get(str(s["id"]))),
             "estimated_arrival_at": times[str(s["id"])], "mine": s["id"] == stop_id} for s in path]
    return {"running": True, "remaining_stop_count": remaining, "estimated_arrival_at": times.get(str(stop_id)),
            "last_position_at": latest["recorded_at"] if latest else None,
            "status": "stale" if stale else "awaiting_position" if latest is None else "arrived" if not remaining else "running",
            "direction": run["direction"], "stops": line, "progress": run.get("progress")}


def next_ride(rides, closed=()):
    """운행 전에 보여 줄 노선·방향 하나를 골라요. 보호자가 다음에 기다릴 버스라서 시간표가 가장 가까운 것으로 정했어요.
    출발 시각이 됐어도 아직 저절로 뜰 수 있는 동안은 그 운행이고, 시간표가 없으면 등원 방향이에요.
    선생님이 확인한 쉬는 날(closed, closed_spans 모양)은 저절로 출발하지 않으니 건너뛰어요."""
    at = now()

    def departure(ride):
        for days in range(8 if ride["depart_at"] else 0):
            day = at.date() + timedelta(days=days)
            leave = datetime.combine(day, ride["depart_at"], KST)
            if (day.isoweekday() in ride["weekdays"] and day not in settings.holidays and not closed_on(day, closed)
                    and at < leave + timedelta(minutes=BUS_LATE_START_MINUTES)):
                return leave
        return at + timedelta(days=8)
    return min(rides, key=lambda r: (departure(r), r["direction"]), default=None)


def waiting(stops, ride):
    """운행 중이 아닐 때는 정류장 이름과 우리 정류장만 줘요."""
    return {"running": False, "stops": [{"name": s["name"], "mine": s["id"] == ride["stop_id"]}
                                        for s in ordered(stops, ride["direction"])] if ride else []}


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
    """같은 원 교직원 누구나 지금 운행을 보고, 시작한 사람은 다른 기기에서도 이어서 운행해요.
    시간표로 저절로 뜬 운행은 아무에게도 mine이 아니어서 선생님 화면이 폰 위치를 모의 운행에 섞어 보내지 않아요."""
    return summary(run) | {"mine": run["teacher_id"] == user.id and not run.get("schedule_id")}
