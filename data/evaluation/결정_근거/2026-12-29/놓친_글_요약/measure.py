"""두 판의 같은 반 글 요약을 차례로 실행해 원문과 결과를 대조해요."""

import argparse
import hashlib
import importlib.util
import json
from collections import Counter
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from agents.llm import model_name
from app.core import ai_runs

HERE = Path(__file__).resolve().parent


def load_summary(base):
    source = base / "apps/api/app/core/missed.py"
    spec = importlib.util.spec_from_file_location("missed", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.PROMPT = base / "agents/prompts" / module.PROMPT.name
    digest = hashlib.sha256(source.read_bytes() + module.PROMPT.read_bytes()).hexdigest()
    return module, digest


def observe(module, posts):
    # 요약 함수가 실패를 빈 배열로 바꾸기 전에 실제 호출의 결과만 세요.
    original = module.ask
    counts = Counter()

    def measured(site, prompt, *args, **kwargs):
        counts["calls"] += 1
        if "json" not in prompt.lower():
            counts["missing_json"] += 1
            raise ValueError("JSON 지시 누락")
        try:
            result = original(site, prompt, *args, **kwargs)
        except Exception as error:
            cause = error.__cause__ or error
            if getattr(cause, "status_code", None) == 400:
                counts["http_400"] += 1
            elif isinstance(cause, TimeoutError) or "Timeout" in type(cause).__name__:
                counts["timeout"] += 1
            elif getattr(error, "format", False):
                counts["format_error"] += 1
            else:
                counts["call_error"] += 1
            raise
        values = result.get("summary") if isinstance(result, dict) else None
        if result is None or result == {}:
            counts["no_response"] += 1
        elif not isinstance(values, list) or not values or not all(
                isinstance(s, str) and s.strip() and "\n" not in s and "\r" not in s for s in values):
            counts["format_error"] += 1
        else:
            counts["valid_lines"] = len(values)
        return result

    with patch.object(module, "ask", measured):
        _, lines, status = module.summary(posts, {})
    line_count = counts.pop("valid_lines", 0)
    calls = counts.pop("calls", 0)
    if calls != 1:
        counts["missing_or_extra_call"] += 1
    return lines, status, dict(summary_calls=calls, summary_failures=sum(counts.values()),
                               failure_types=dict(counts), returned_lines=line_count,
                               recheck_calls=0, recheck_failures=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, default=HERE / "before")
    parser.add_argument("--after", type=Path, default=HERE / "after")
    parser.add_argument("--ids", help="쉼표로 나눈 문항 id")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    output = args.out.resolve()
    if output.is_relative_to("/dev") or args.repeat < 1:
        parser.error("일반 출력 파일과 양의 횟수가 필요해요")
    for line in (HERE / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != digest:
            parser.error(f"{name}이 고정본과 달라요")
    cases = json.loads((HERE / "cases.json").read_text())
    if args.ids:
        selected = set(args.ids.split(","))
        cases = [item for item in cases if item["id"] in selected]
        if len(cases) != len(selected):
            parser.error("알 수 없는 문항 id가 있어요")
    versions = {"before": load_summary(args.before), "after": load_summary(args.after)}
    model = model_name("DOCUMENT")
    totals = {version: Counter(summary_calls=0, summary_failures=0, recheck_calls=0, recheck_failures=0,
                               summary_failed=0) for version in versions}
    with output.open("x", encoding="utf-8") as target, patch.object(ai_runs, "record", return_value=None):
        for run in range(args.repeat):
            for i, item in enumerate(cases):
                posts = [{"id": n, "body": body} for n, body in enumerate(item["posts"], 1)]
                for version in (reversed(versions) if (i + run) % 2 else versions):
                    module, digest = versions[version]
                    start = monotonic()
                    lines, status, measured = observe(module, posts)
                    total = totals[version]
                    for key in ("summary_calls", "summary_failures", "recheck_calls", "recheck_failures"):
                        total[key] += measured[key]
                    total["summary_failed"] += int(status == "summary_failed")
                    total.update(measured["failure_types"])
                    row = dict(id=item["id"], run=run+1, version=version, model=model, source_sha256=digest,
                               status=status, summary=lines, **measured, elapsed_ms=round(1000*(monotonic()-start)))
                    print(json.dumps(row, ensure_ascii=False), file=target, flush=True)
                print(f"[TEST] {item['id']} {run+1}/{args.repeat}", flush=True)
    valid = not any(t["summary_failures"] or t["recheck_failures"] for t in totals.values())
    report = json.dumps(dict(valid_for_scoring=valid, counts=totals), ensure_ascii=False)
    output.with_suffix(".summary.json").write_text(report+"\n")
    print("[TEST]", report)
    if not valid:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
