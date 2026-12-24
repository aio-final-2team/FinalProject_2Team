"""[TEST] 모의 운행을 정류장마다 30초 멈추게 할 때와 쉬지 않을 때, 우리 정류장 도착 예정이 얼마나 흔들리는지 재요.

시연 노선(정류장 6개)·등원 방향·우리 정류장 넷째·1분 주기로 돌려요. 실행: PYTHONPATH=apps/api:. python 이 파일
"""

from datetime import datetime, timedelta

from app.core import bus as rules
from app.core.schedule import KST
from app.mock import seed

START = datetime(2026, 12, 23, 8, 20, tzinfo=KST)
MINE = seed.BUS_STOPS[3]["id"]


def dwelling(run, stops, since, until):
    """비교안: 정류장마다 STOP_SECONDS 멈췄다 떠나요."""
    path, points, arrive = rules.ordered(stops, run["direction"]), [], run["started_at"]
    for before, stop in zip([None, *path], path):
        leave = arrive + timedelta(seconds=rules.STOP_SECONDS) if before else arrive
        if before:
            arrive = leave + timedelta(seconds=rules.distance(before, stop) / rules.DEFAULT_SPEED)
            if until < arrive:
                share = max((until - leave) / (arrive - leave), 0)
                if since is None or until > since:
                    points.append(({k: before[k] + (stop[k] - before[k]) * share for k in ("latitude", "longitude")}, until))
                return points
        if since is None or arrive > since:
            points.append(({k: stop[k] for k in ("latitude", "longitude")}, arrive))
    return points


def trace(simulate):
    run = {"direction": "inbound", "started_at": START, "stop_arrivals": {}, "progress": None, "status": "running"}
    since, positions, etas = None, [], []
    for minute in range(15):
        now = START + timedelta(minutes=minute, seconds=1)
        for point, at in simulate(run, seed.BUS_STOPS, since, now):
            positions.append(point | {"recorded_at": at})
            rules.advance(run, seed.BUS_STOPS, positions[-1])
            since = at
        view = rules.view(run, seed.BUS_STOPS, positions, MINE)
        if view["remaining_stop_count"] == 0:
            return etas, datetime.fromisoformat(run["stop_arrivals"][str(MINE)])
        etas.append(view["estimated_arrival_at"])


for name, simulate in (("쉬지 않음(고른 것)", rules.simulated), ("정류장마다 30초 멈춤", dwelling)):
    etas, arrived = trace(simulate)
    jumps = [abs((b - a).total_seconds()) for a, b in zip(etas, etas[1:])]
    late = [(eta - arrived).total_seconds() for eta in etas]
    print(f"| {name} | {arrived:%H:%M:%S} | {' · '.join(f'{e:%H:%M:%S}' for e in etas)} | {max(jumps):.0f}초 | {min(late):+.0f}~{max(late):+.0f}초 |")
