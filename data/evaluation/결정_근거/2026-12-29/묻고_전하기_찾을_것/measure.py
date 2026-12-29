"""[TEST] 질문 하나마다 격리된 두 판을 교대로 실행하고 응답을 JSONL로 남겨요."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import date

HERE = Path(__file__).resolve().parent


def evaluate(case, offline):
    from agents import ask, llm
    from app.core import parent_ask
    calls = []
    class Model:
        def json(self, system, user):
            data = json.loads(user)
            entry = {"stage": "review" if "lines" in data else "plan", "start": time.monotonic()-start}
            calls.append(entry)
            try:
                if offline:
                    answer = ({"yes": False} if "lines" in data else
                            {"look": [{"what": w} for w in ("photos", "meal", "supplies", "calendar", "pickup")],
                             "risk_level": "normal"})
                else:
                    answer = ask.ask("묻고 전하기 계획", system, data, ask.NO_PERSON)
                entry["response"] = answer
                return answer
            except Exception as exc:
                entry["error"] = type(exc).__name__
                cause = exc.__cause__ or exc
                entry["cause"] = type(cause).__name__
                entry["format_error"] = bool(getattr(exc,"format",False))
                entry["status"] = getattr(cause, "status_code", None)
                entry["code"] = getattr(cause, "code", None)
                raise
            finally:
                entry["end"] = time.monotonic()-start

    previous = [tuple(map(date.fromisoformat, interval)) for interval in case.get("previous", [])]
    start = time.monotonic()
    plan = parent_ask.plan(case["q"], case.get("recent", []), previous=previous,
                           today=date.fromisoformat(case["today"]), model=Model())
    elapsed = time.monotonic() - start
    snapshots = [dict(call) for call in calls]
    review = next((c for c in snapshots if c["stage"] == "review"), None)
    handoff = plan.get("source") == "rule"
    return dict(model=llm.model_name("SUPERVISOR"), plan=plan, calls=snapshots, elapsed=elapsed,
                review=review is not None,
                review_seconds=(review.get("end", elapsed)-review["start"] if review else None),
                timeout=handoff and elapsed >= parent_ask.DEADLINE - .005,
                review_timeout=bool(review and handoff and elapsed >= parent_ask.DEADLINE - .005))


def recheck_stats(row):
    checks = [c for c in row.get("calls", []) if c.get("stage") == "review"]
    failures = dict(no_response=0, invalid_format=0, http_400=0, timeout=0, other=0)
    for call in checks:
        answer = call.get("response", call.get("result"))
        if row.get("review_timeout") or "Timeout" in str(call.get("cause")):
            reason = "timeout"
        elif call.get("status") == 400:
            reason = "http_400"
        elif call.get("format_error") or (answer is not None and
               (not isinstance(answer, dict) or type(answer.get("yes")) is not bool)):
            reason = "invalid_format"
        elif answer is None:
            reason = "no_response"
        elif row.get("plan", {}).get("source") == "rule" or call.get("error"):
            reason = "other"
        else:
            continue
        failures[reason] += 1
    return dict(attempts=len(checks), failed=sum(failures.values()), **failures)


def summarize(rows):
    failed = 0
    for side in ("old", "new"):
        records = [row for row in rows if row["side"] == side]
        stats = [row.get("recheck") or recheck_stats(row) for row in records]
        total = {k:sum(s[k] for s in stats) for k in recheck_stats({})}
        failed += total["failed"]
        total["timeout_rate"] = total["timeout"]/total["attempts"] if total["attempts"] else None
        print("[TEST]", side, "recheck", json.dumps(total), flush=True)
    if failed or any(r.get("error") for r in rows):
        print("[TEST] 판정 불가. 호출 실패를 고친 뒤 다시 재세요.")
        return 1
    return 0


def worker(root, offline):
    root = Path(root).resolve()
    os.chdir(root)
    sys.path[:0] = [str(root), str(root / "apps/api")]
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["DATABASE_URL"] = "postgresql://none:none@127.0.0.1:1/none"
    from app.core import ai_runs
    ai_runs.record = lambda *a, **kw: None
    for line in sys.stdin:
        case = json.loads(line)
        try:
            data = evaluate(case, offline)
        except Exception as exc:
            import traceback
            stack = traceback.extract_tb(exc.__traceback__)
            last = stack[-1]
            data = {"error": type(exc).__name__, "error_id": case["id"],
                    "traceback": f"{Path(last.filename).name}:{last.lineno} {last.name}: {last.line}",
                    "detail": traceback.format_exception_only(type(exc), exc)[0].strip()[:240]
                              if isinstance(exc, (TypeError, ValueError, AttributeError, KeyError)) else type(exc).__name__}
            print(f"[TEST] {case['id']} {data['error']} {data['traceback']}", file=sys.stderr, flush=True)
        print(json.dumps(data, ensure_ascii=False, default=str), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--ids", nargs="+", help="공백 또는 쉼표로 구분한 문항 ID")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--offline", action="store_true", help="고정 응답만 검사해요")
    args = parser.parse_args()
    if args.repeat < 1 or args.old.resolve() == args.new.resolve():
        parser.error("서로 다른 두 판과 양의 횟수가 필요해요")
    if args.out.resolve().is_relative_to(Path("/dev")):
        parser.error("일반 결과 파일이 필요해요")
    bank = json.loads((HERE / "cases.json").read_text())
    ids = {item for group in args.ids or [] for item in group.split(",")}
    cases = [dict({"today": bank["today"]}, **c) for c in bank["cases"] if not ids or c["id"] in ids]
    if ids - {c["id"] for c in cases}:
        parser.error("없는 문항 ID")
    roots = {"old": args.old.resolve(), "new": args.new.resolve()}
    for root in roots.values():
        if not (root / "agents/ask.py").is_file() or not (root / "apps/api/app").is_dir():
            parser.error("agents와 apps/api가 든 판별 저장소 루트를 주세요")
    procs = {}
    errors = 0
    with args.out.open("x", encoding="utf-8") as out:
        try:
            for label, root in roots.items():
                procs[label] = subprocess.Popen(
                    [sys.executable, "-u", str(Path(__file__).resolve()), "--worker", str(root), str(int(args.offline))],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=root,
                    env={**os.environ, "PYTHONPATH": f"{root}:{root}/apps/api", "PYTHONDONTWRITEBYTECODE": "1"})
            for n in range(args.repeat):
                for i, c in enumerate(cases):
                    for label in (("old", "new") if (n+i)%2 == 0 else ("new", "old")):
                        proc = procs[label]
                        start = time.monotonic()
                        print(json.dumps(c, ensure_ascii=False), file=proc.stdin, flush=True)
                        result = json.loads(proc.stdout.readline())
                        errors += "error" in result
                        result["recheck"] = recheck_stats(result)
                        row = dict(tag="[TEST]", id=c["id"], group=c["group"], side=label,
                                   repeat=n+1, offline=args.offline, seconds=round(time.monotonic()-start,3),
                                   q=c["q"], expected=c["expected"], **result)
                        print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
        finally:
            for proc in procs.values():
                proc.stdin.close()
                proc.stdout.close()
                if proc.wait() != 0:
                    errors += 1
    print(f"[TEST] {len(cases)} × 2 × {args.repeat} = {len(cases)*2*args.repeat}, errors={errors}")
    if summarize([json.loads(s) for s in args.out.read_text().splitlines()]) or errors:
        raise SystemExit(1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--summary"]:
        raise SystemExit(summarize([json.loads(s) for s in Path(sys.argv[2]).read_text().splitlines()]))
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], bool(int(sys.argv[3])))
    else:
        main()
