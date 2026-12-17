"""격리 시험 DB의 가상 원 하나에서 세 API의 p95를 기준판과 비교해요.

공용 testdb.sh가 설정한 TEST_DATABASE_URL만 사용해요. --baseline은 기준 커밋의
읽기 전용 사본이고 각 판은 별도 프로세스로 실행해 같은 DB를 순서대로 비우고 써요.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


def measure(root, samples, warmup):
    os.chdir(root)
    sys.path[:0] = [str(root), str(root / "apps/api")]
    from sqlalchemy.engine import make_url
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if url.host not in ("127.0.0.1", "localhost") or url.port in (None, 5432) or not url.database.startswith("t_"):
        raise ValueError("공용 래퍼의 격리 시험 DB만 사용해요")
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    os.environ["DATA_BACKEND"] = "db"
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import text
    from app.core import db, users
    from app.core.auth import issue_token
    from app.mock import seed
    from db.seeds.demo import seed_demo
    from db.seeds.history import seed_notes
    from datetime import date
    config = Config(str(root / "apps/api/alembic.ini"))
    command.upgrade(config, "head")
    try:
        with db.transaction() as connection:
            seed_demo(connection, write_media=False, signup_data=False)
            seed_notes(connection, [date(2026, 12, 15)])
            connection.execute(text("""INSERT INTO cards(id,org_id,request_id,kind,status,assignee_id,draft,due_at,created_at,updated_at)
                SELECT md5('pii-perf:'||id::text)::uuid,org_id,id,'reply_draft','pending',:teacher,
                  '{"body":"[TEST] 성능 시험 초안"}'::jsonb,'2026-12-18T09:00:00+09:00',
                  '2026-12-15T09:00:00+09:00','2026-12-15T09:00:00+09:00'
                FROM requests WHERE type='inquiry'"""), {"teacher": seed.TEACHER})
        teacher = users.get_user(seed.TEACHER)
        headers = {"Authorization": "Bearer " + issue_token(teacher)}
        from app.main import app
        endpoints = {"roster": f"/classrooms/{seed.CLASS_STAR}/children",
                     "notes": f"/daily-notes?date=2026-12-15&classroom_id={seed.CLASS_STAR}&size=100",
                     "inbox": "/cards?size=100"}
        result = {}
        with TestClient(app) as client:
            timings = {name: [] for name in endpoints}
            # 세 API를 번갈아 호출해 장시간 부하 변화가 한 API에만 몰리지 않게 해요.
            for iteration in range(warmup + samples):
                for name, path in endpoints.items():
                    start = time.perf_counter_ns()
                    response = client.get("/api/v1" + path, headers=headers)
                    elapsed = (time.perf_counter_ns() - start) / 1_000_000
                    response.raise_for_status()
                    body = response.json()
                    if not body["items"]:
                        raise ValueError("빈 목록으로 성능을 측정할 수 없어요")
                    if iteration >= warmup:
                        timings[name].append(elapsed)
                    result[name] = {"items": len(body["items"]), "response_fields": sorted(body),
                                    "response_sha256": hashlib.sha256(response.content).hexdigest()}
            for name, times in timings.items():
                result[name].update(p95_ms=sorted(times)[math.ceil(samples * .95) - 1], samples=samples,
                                    min_ms=min(times), max_ms=max(times))
        return result
    finally:
        command.downgrade(config, "base")
        db.get_engine().dispose()


def compare(baseline, current, samples=100, warmup=10, *, reverse=False):
    results = {}
    order = [("baseline", baseline), ("current", current)]
    for name, root in (list(reversed(order)) if reverse else order):
        output = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--measure", "--root", str(root),
            "--samples", str(samples), "--warmup", str(warmup)], check=True, capture_output=True, text=True)
        results[name] = json.loads(output.stdout)
    results["change_percent"] = {name: (results["current"][name]["p95_ms"] /
        results["baseline"][name]["p95_ms"] - 1) * 100 for name in results["baseline"]}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--measure", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--reverse", action="store_true", help="현재판부터 재서 공유 부하의 순서 영향을 확인해요")
    args = parser.parse_args()
    if args.samples < 20 or args.warmup < 1 or (not args.measure and args.baseline is None):
        parser.error("기준판·20회 이상 표본·1회 이상 준비 호출이 필요해요")
    result = measure(args.root.resolve(), args.samples, args.warmup) if args.measure else compare(
        args.baseline.resolve(), args.root.resolve(), args.samples, args.warmup, reverse=args.reverse)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
