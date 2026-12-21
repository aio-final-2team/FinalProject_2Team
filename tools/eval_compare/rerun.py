"""회복한 503도 포함해 같은 회차의 두 안을 본측정 순서로 다시 재요."""

import argparse
import json
import os
import time
from collections import defaultdict
from pathlib import Path

from tools.eval_compare import env, run

RESULT = "rerun-503.jsonl"


def affected(row):
    return any(c.get("status_code") == 503 for s in row["steps"] for c in s.get("calls", []))


def targets(raw, cases, mode):
    pairs = defaultdict(list)
    for path in sorted(raw.glob("*.jsonl")):
        if path.name == RESULT:
            continue
        for line in path.read_text().splitlines():
            row = json.loads(line)
            key = row["case_id"], row["rep"]
            if row["mode"] == mode and cases[key[0]]["category"] != "시연":
                pairs[key].append(row)
    if not pairs:
        raise ValueError(f"[TEST] {mode} 원본 행이 없어요")
    for key, pair in pairs.items():
        if "".join(r["design"] for r in pair) != ("AB" if key[1] % 2 else "BA"):
            raise ValueError(f"[TEST] 원본 짝 또는 순서 오류 {key}")
    return [key for key, pair in pairs.items() if any(map(affected, pair))]


def measure(pending, cases, measurement, out):
    for attempt in range(1, 4):
        if not pending:
            break
        print(f"[TEST] 재측정 {attempt}차 {len(pending)}짝, 60초 대기", flush=True)
        time.sleep(60)
        again = []
        for key, rep in pending:
            pair = list(measurement.pair(cases[key], rep))
            for row in pair:
                original = {k: row[k] for k in ("case_id", "rep", "design")}
                print(json.dumps(dict(row, attempt=attempt, replaces=original), ensure_ascii=False), file=out, flush=True)
            if any(map(affected, pair)):
                again.append((key, rep))
        pending = again
    print(f"[TEST] 재측정 종료, 원본 유지 {len(pending)}짝")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=[1], default=1)
    parser.add_argument("--max-api-calls", type=int, default=3000)
    parser.add_argument("--backend", choices=("shared", "own"), default="shared")
    parser.add_argument("--run-dir", type=Path, help="실행 기록(raw/)이 있는 폴더. 기본은 FOLDER예요.")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if folder == run.OUTPUT or args.max_api_calls < 1:
        parser.error("[TEST] 새 폴더와 양수인 전송 상한이 필요해요")
    cases = {c["id"]: c for c in run.ordered_cases(folder / "cases.json", folder, None)}
    raw = (args.run_dir.resolve() if args.run_dir else folder) / "raw"
    pending = targets(raw, cases, "live")
    if pending and not os.getenv("OPENAI_API_KEY"):
        parser.error("[TEST] 실측 키가 필요해요")
    env.configure()
    with (raw / RESULT).open("x", encoding="utf-8") as out:
        if pending:
            measure(pending, cases, run.Measurement(folder, True, args.max_api_calls, args.backend), out)


if __name__ == "__main__":
    main()
