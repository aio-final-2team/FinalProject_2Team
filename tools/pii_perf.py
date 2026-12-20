"""격리 시험 DB의 가상 원 하나에서 세 API의 p95를 기준판과 비교해요.

폐기용 시험 DB의 TEST_DATABASE_URL만 사용해요. --baseline은 기준 커밋의
읽기 전용 사본이고 각 판은 별도 프로세스로 실행해 같은 DB를 순서대로 비우고 써요.
"""

import argparse
import cProfile
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import pstats
from pathlib import Path
import subprocess
import sys
import time
from statistics import median
from timeit import repeat


def snapshot():
    available = next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    return {"at": datetime.now(timezone.utc).isoformat(), "loadavg": os.getloadavg(),
            "cpu_count": os.cpu_count(), "mem_available_gb": int(available) / 1024 ** 2}


def measure(root, samples, warmup, *, cost_source=None):
    os.chdir(root)
    sys.path[:0] = [str(root), str(root / "apps/api"), str(Path(__file__).resolve().parents[1])]
    from sqlalchemy.engine import make_url
    url = make_url(os.environ["TEST_DATABASE_URL"])
    if url.host not in ("127.0.0.1", "localhost") or url.port in (None, 5432) or not url.database.startswith("t_"):
        raise ValueError("폐기용 시험 DB만 사용해요")
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    os.environ["DATA_BACKEND"] = "db"
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import event
    from app.core import db, users
    from app.core.auth import issue_token
    from app.mock import seed
    from db.seeds.demo import seed_demo
    from db.seeds.history import seed_notes
    from db.seeds.performance import seed_inquiry_cards
    from datetime import date
    config = Config(str(root / "apps/api/alembic.ini"))
    command.upgrade(config, "head")
    try:
        with db.transaction() as connection:
            seed_demo(connection, write_media=False, signup_data=False)
            seed_notes(connection, [date(2026, 12, 15)])
            seed_inquiry_cards(connection, seed.TEACHER)
        teacher = users.get_user(seed.TEACHER)
        headers = {"Authorization": "Bearer " + issue_token(teacher)}
        from app.main import app
        endpoints = {"roster": f"/classrooms/{seed.CLASS_STAR}/children",
                     "notes": f"/daily-notes?date=2026-12-15&classroom_id={seed.CLASS_STAR}&size=100",
                     "inbox": "/cards?size=100"}
        result = {}
        with TestClient(app) as client:
            if cost_source is not None:
                return screen_costs(client, endpoints, headers, cost_source)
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
                                    min_ms=min(times), max_ms=max(times), timings_ms=times)
            # 계측은 표본 수집이 끝난 뒤 별도 호출에서만 한다. 동기 endpoint 스레드도 프로파일한다.
            import fastapi.routing as routing
            original = routing.run_in_threadpool
            profile = cProfile.Profile()

            async def profiled(func, *args, **kwargs):
                return await original(lambda: profile.runcall(func, *args, **kwargs))

            queries = []

            def query(connection, cursor, statement, parameters, context, many):
                queries.append(hashlib.sha256(statement.encode()).hexdigest())

            routing.run_in_threadpool = profiled
            event.listen(db.get_engine(), "before_cursor_execute", query)
            try:
                for name, path in endpoints.items():
                    profile.clear()
                    queries.clear()
                    client.get("/api/v1" + path, headers=headers).raise_for_status()
                    stats = pstats.Stats(profile).stats
                    top = sorted(stats.items(), key=lambda item: item[1][3], reverse=True)[:30]
                    result[name]["diagnostics"] = {"sql_count": len(queries), "sql_fingerprints": queries.copy(),
                        "profile": [{"file": str(Path(key[0]).relative_to(root)) if Path(key[0]).is_relative_to(root)
                                     else key[0], "line": key[1], "function": key[2], "calls": value[1],
                                     "self_ms": value[2] * 1000, "cumulative_ms": value[3] * 1000}
                                    for key, value in top]}
            finally:
                routing.run_in_threadpool = original
                event.remove(db.get_engine(), "before_cursor_execute", query)
        return result
    finally:
        command.downgrade(config, "base")
        db.get_engine().dispose()


def operation_cost(operation, rows, *, iterations=1000, rounds=5):
    """DB 없이 같은 행 묶음을 반복해 µs/행 원본과 중앙값을 반환해요."""
    if not rows or iterations < 1 or rounds < 3:
        raise ValueError("빈 행 없이 1회 이상 반복·3회 이상 측정이 필요해요")

    def batch():
        for row in rows:
            operation(row)

    batch()  # 키·필드 캐시와 코드 경로를 데운 뒤 잰다.
    raw = [seconds * 1_000_000 / iterations / len(rows)
           for seconds in repeat(batch, number=iterations, repeat=rounds)]
    return {"rounds_us_per_row": raw, "median_us_per_row": median(raw)}


def primitive_costs(*, iterations=1000, rounds=5):
    from datetime import date
    from app.core import field_crypto as crypto, pii_fields as pii

    fixtures = {"children": {"display_name": "[TEST] 가상아이", "birth_date": date(2021, 2, 17)},
                "users": {"display_name": "[TEST] 가상교사"},
                "accounts": {"display_name": "[TEST] 가상보호자", "phone": "01000004321", "kakao_id": "Test-Kakao"},
                "phone_verifications": {"phone": "01000004321"}, "invites": {"phone": "01000004321"}}
    result = {}
    for table, plain in fixtures.items():
        fields = [f for f in pii.FIELDS if f.table == table and not f.index_only]
        values = {f.column: plain[f.column].isoformat() if f.kind == "date" else plain[f.column] for f in fields}
        stored = pii.write_row(plain, table)
        assert {key: pii.read_row(stored, table)[key] for key in plain} == plain
        options = {"iterations": iterations, "rounds": rounds}
        operations = {
            "encrypt": lambda row: [crypto.encrypt(row[f.column], field=f.name) for f in fields],
            "decrypt": lambda row: [crypto.decrypt(row[f.column], field=f.name) for f in fields],
            "blind_index": lambda row: [crypto.blind_index(row[f.column], field=f.name,
                normalize=crypto.normalize_phone if f.normalize == "phone" else str)
                for f in fields if f.index_column],
            "read_row": lambda row: pii.read_row(row, table),
            "write_row": lambda row: pii.write_row(row, table),
        }
        result[table] = {"encrypted_columns": len(fields),
                         "index_columns": sum(bool(f.index_column) for f in fields),
                         "operations": {name: operation_cost(op, [stored if name in ("decrypt", "read_row")
                                                                  else values if name != "write_row" else plain], **options)
                                        for name, op in operations.items() if name != "blind_index" or any(f.index_column for f in fields)}}
    dedupe = next(f for f in pii.FIELDS if f.index_only)
    result[dedupe.name] = {"encrypted_columns": 0, "index_columns": 1, "operations": {
        "blind_index": operation_cost(lambda value: crypto.blind_index(value, field=dedupe.name, normalize=str),
                                      ['00000000-0000-0000-0000-000000000001:["[TEST] 인계자","친척"]'],
                                      iterations=iterations, rounds=rounds)}}
    return result


def row_inventory(client, endpoints, headers):
    """실제 GET의 인증·endpoint 스레드에서 읽은 행을 모아요. 값은 출력하지 않아요."""
    import fastapi.routing as routing
    import fastapi.dependencies.utils as dependencies
    from app.core import field_crypto as crypto, pii_fields as pii

    original = routing.run_in_threadpool
    dependency_original = dependencies.run_in_threadpool
    codes = {getattr(crypto, name).__code__: name for name in ("encrypt", "decrypt", "blind_index")}
    groups, calls = {}, Counter()

    def capture(frame, event, arg):
        if event != "call":
            return
        if frame.f_code in codes:
            name = codes[frame.f_code]
            calls[name] += 1
            if frame.f_locals.get("token" if name == "decrypt" else "value") is not None:
                calls[name + "_nonnull"] += 1
        if frame.f_code == crypto.decrypt.__code__:
            caller = frame.f_back
            while caller is not None and caller.f_code != pii.read_row.__code__:
                caller = caller.f_back
            if caller is None:  # read_row는 아래에서 행 전체를 한 번만 모아요.
                field, value = frame.f_locals["field"], frame.f_locals["token"]
                shape = ("value_cell", field, value is None)
                group = groups.setdefault(shape, {"table": None, "aliases": {"value": field},
                    "fields": {"value": field}, "source": ("value_codec", 0, frame.f_back.f_code.co_name),
                    "operation": "decrypt", "rows": []})
                group["rows"].append({"value": value})
        if frame.f_code != pii.read_row.__code__ or frame.f_locals["row"] is None:
            return
        local = frame.f_locals
        row, table, aliases = local["row"], local["table"], local["aliases"]
        fields = {f.column: f.name for f in pii.FIELDS if f.table == table and not f.index_only} | aliases
        fields = {key: value for key, value in fields.items() if key in row}
        caller = frame.f_back
        source = (str(Path(caller.f_code.co_filename).resolve().relative_to(Path(__file__).resolve().parents[1])),
                  caller.f_lineno, caller.f_code.co_name)
        shape = (table, tuple(aliases.items()), tuple(row), tuple((key, row[key] is None) for key in fields), source)
        group = groups.setdefault(shape, {"table": table, "aliases": dict(aliases), "fields": fields,
                                          "source": source, "rows": []})
        group["rows"].append(row)

    async def recorded(func, *args, **kwargs):
        def run():
            previous = sys.getprofile()
            sys.setprofile(capture)
            try:
                return func(*args, **kwargs)
            finally:
                sys.setprofile(previous)
        return await original(run)

    inventory = {}
    routing.run_in_threadpool = recorded
    dependencies.run_in_threadpool = recorded
    try:
        for name, path in endpoints.items():
            groups.clear()
            calls.clear()
            response = client.get("/api/v1" + path, headers=headers)
            response.raise_for_status()
            inventory[name] = {"items": len(response.json()["items"]),
                               "response_sha256": hashlib.sha256(response.content).hexdigest(),
                               "calls": dict(calls), "groups": list(groups.values())}
    finally:
        routing.run_in_threadpool = original
        dependencies.run_in_threadpool = dependency_original
    return inventory


def screen_costs(client, endpoints, headers, source, *, iterations=1000, rounds=5):
    from sqlalchemy import event
    from app.core import db, field_crypto as crypto, pii_fields as pii

    raw_http = source.read_bytes()
    http = json.loads(raw_http)
    if len(http["rounds"]) < 3:
        raise ValueError("HTTP 비교 원본 3쌍 이상이 필요해요")
    before = snapshot()
    inventory = row_inventory(client, endpoints, headers)
    result = {"http_source_sha256": hashlib.sha256(raw_http).hexdigest(), "iterations": iterations,
              "rounds": rounds, "screens": {}, "python": sys.version,
              "code_sha256": {path: hashlib.sha256((Path(__file__).resolve().parents[1] / path).read_bytes()).hexdigest()
                              for path in ("tools/pii_perf.py", "apps/api/app/core/field_crypto.py",
                                           "apps/api/app/core/pii_fields.py")}}

    def forbid_query(*args, **kwargs):
        raise AssertionError("미세 측정 중 DB를 조회할 수 없어요")

    event.listen(db.get_engine(), "before_cursor_execute", forbid_query)
    try:
        result["primitives"] = primitive_costs(iterations=iterations, rounds=rounds)
        for api, inventory_item in inventory.items():
            for pair in http["rounds"]:
                if any(inventory_item[key] != pair["current"][api][key] for key in ("items", "response_sha256")):
                    raise ValueError("행 수·응답이 HTTP 원본의 현재판과 달라요")
            groups = []
            for group in inventory_item["groups"]:
                rows, table, aliases = group["rows"], group["table"], group["aliases"]
                if group.get("operation") == "decrypt":
                    def operation(row):
                        return crypto.decrypt(row["value"], field=aliases["value"])
                else:
                    def operation(row):
                        return pii.read_row(row, table, **aliases)
                read = operation_cost(operation, rows,
                                      iterations=iterations, rounds=rounds)
                copy = operation_cost(dict, rows, iterations=iterations, rounds=rounds)
                nonnull = sum(row[key] is not None for row in rows for key in group["fields"])
                groups.append({key: group[key] for key in ("table", "aliases", "fields", "source")} | {
                    "rows": len(rows), "columns_per_row": len(group["fields"]), "nonnull_cells": nonnull,
                    "read_row": read, "dict_copy": copy,
                    "extra_ms": (read["median_us_per_row"] - copy["median_us_per_row"]) * len(rows) / 1000})
            cells = sum(g["nonnull_cells"] for g in groups)
            if cells != inventory_item["calls"].get("decrypt_nonnull", 0):
                raise ValueError("행 밖의 복호화가 있어 화면 비용을 빠짐없이 환산할 수 없어요")
            deltas = [pair["current"][api]["p95_ms"] - pair["baseline"][api]["p95_ms"] for pair in http["rounds"]]
            extra, delta = sum(g["extra_ms"] for g in groups), median(deltas)
            result["screens"][api] = {key: inventory_item[key] for key in ("items", "response_sha256", "calls")} | {
                "groups": groups, "processed_rows": sum(g["rows"] for g in groups), "nonnull_cells": cells,
                "helper_total_ms": sum(g["read_row"]["median_us_per_row"] * g["rows"] / 1000 for g in groups),
                "dict_copy_ms": sum(g["dict_copy"]["median_us_per_row"] * g["rows"] / 1000 for g in groups),
                "estimated_extra_ms": extra, "http_delta_rounds_ms": deltas, "http_median_delta_ms": delta,
                "http_median_change_percent": median(pair["change_percent"][api] for pair in http["rounds"]),
                "same_direction": extra * delta > 0, "http_to_micro_ratio": delta / extra if extra else None}
    finally:
        event.remove(db.get_engine(), "before_cursor_execute", forbid_query)
    result["micro_db_queries"] = 0
    result["environment"] = {"before": before, "after": snapshot()}
    return result


def compare(baseline, current, samples=100, warmup=10, *, reverse=False, rounds=3):
    results = {"rounds": []}
    for number in range(rounds):
        order = [("baseline", baseline), ("current", current)]
        if reverse != bool(number % 2):
            order.reverse()
        pair = {"order": [name for name, _ in order], "environment": {}}
        for name, root in order:
            before = snapshot()
            output = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--measure", "--root", str(root),
                "--samples", str(samples), "--warmup", str(warmup)], check=True, capture_output=True, text=True)
            pair[name] = json.loads(output.stdout)
            pair["environment"][name] = {"before": before, "after": snapshot()}
        pair["change_percent"] = {name: (pair["current"][name]["p95_ms"] /
            pair["baseline"][name]["p95_ms"] - 1) * 100 for name in pair["baseline"]}
        results["rounds"].append(pair)
    results["change_percent"] = {api: median(pair["change_percent"][api] for pair in results["rounds"])
                                 for api in results["rounds"][0]["baseline"]}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--measure", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--micro", action="store_true", help="실제 화면의 행을 DB 없이 재서 기존 HTTP 원본과 대조해요")
    parser.add_argument("--http-results", type=Path, help="--micro에서 대조할 기존 3쌍 HTTP JSON")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--reverse", action="store_true", help="현재판부터 재서 공유 부하의 순서 영향을 확인해요")
    args = parser.parse_args()
    if args.micro and (args.http_results is None or args.measure):
        parser.error("--micro에는 --http-results가 필요하고 --measure와 함께 쓸 수 없어요")
    if args.samples < 20 or args.warmup < 1 or (not args.measure and not args.micro and args.baseline is None):
        parser.error("기준판·20회 이상 표본·1회 이상 준비 호출이 필요해요")
    result = measure(args.root.resolve(), args.samples, args.warmup,
                     cost_source=args.http_results if args.micro else None) if args.measure or args.micro else compare(
        args.baseline.resolve(), args.root.resolve(), args.samples, args.warmup, reverse=args.reverse)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
