"""동승 선생님이 가상 노선을 한 번 운행해 보호자 화면에서 도착 안내를 확인해요.

로컬 시연 API와 가상 교직원 토큰만 사용해요. 지도 없이 고정 정류장 사이를
직선으로 나누어 보내요. 실제 길·교통 상황을 보여 주는 도구는 아니에요.
"""

import argparse
import os
from time import sleep
from urllib.parse import urlsplit

import httpx


def simulate(client, direction, interval):
    routes = client.get("/api/v1/bus/routes")
    routes.raise_for_status()
    route = next(r for r in routes.json()["items"] if r["name"] == "시연 버스(가상)")
    result = client.post(f"/api/v1/bus/routes/{route['id']}/runs", json={"direction": direction})
    result.raise_for_status()
    run_id = result.json()["id"]
    stops = sorted(route["stops"], key=lambda s: s["stop_order"], reverse=direction == "outbound")
    try:
        for a, b in zip([stops[0], *stops[:-1]], stops):
            for step in range(1, 6):
                point = {key: a[key] + (b[key] - a[key]) * step / 5 for key in ("latitude", "longitude")}
                result = client.post(f"/api/v1/bus/runs/{run_id}/positions", json=point)
                result.raise_for_status()
                sleep(interval)
    finally:
        ended = client.post(f"/api/v1/bus/runs/{run_id}/end")
        ended.raise_for_status()
    return ended.json()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--direction", choices=("inbound", "outbound"), default="inbound")
    parser.add_argument("--interval", type=float, default=1)
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.hostname not in ("localhost", "127.0.0.1", "::1") or args.interval < 0:
        parser.error("로컬 시연 주소와 0 이상 간격을 사용해 주세요.")
    token = os.environ.get("BUS_DEMO_TOKEN")
    if not token:
        parser.error("가상 교직원 토큰을 BUS_DEMO_TOKEN에 넣어 주세요.")
    with httpx.Client(base_url=args.base_url, headers={"Authorization": f"Bearer {token}"}, timeout=10) as client:
        result = simulate(client, args.direction, args.interval)
    print(f"모의 운행 종료: {result['id']}")


if __name__ == "__main__":
    main()
