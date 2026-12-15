"""T38 자기 성찰 실제 LLM 통제 평가 20건 — 재작성 0회와 최대 2회 비교(T38 결과서 8.3).

12/02 독립 검증 때 로컬에서 쓴 실행 도구(run_t38_reflection.py)를 저장소용으로 줄여 옮겼다.

- 사례: data/evaluation/daily_note/t38_controlled_cases.json(가상 자료 20건).
  주입 방식은 none(정상 입력), first(첫 작성 답만 주입), persistent(작성 답 세 번 모두 주입).
- 재작성 횟수: --max-returns 0|2. 평가하는 동안에만 daily_note.MAX_RETURNS를 바꾸고 끝나면 되돌린다(제품 코드는 그대로).
- --offline: 실제 모델 대신 대역으로 흐름만 확인한다. 네트워크를 막고 API 비용은 0원이다.
- --live: 실제 OpenAI 호출. OPENAI_API_KEY 환경변수와 깨끗한 작업 트리가 필요하다.
  호출 상한(--max-api-calls, 기본 160)은 같은 --out 폴더의 calls.jsonl로 두 조건을 합쳐 센다.
  그래서 두 조건은 반드시 같은 --out으로 돌린다(다른 폴더면 상한을 따로 센다).
- 상한에 닿거나 오류로 20건을 다 못 끝내면 summary.json의 complete가 false이고 종료 코드 1이다.
  이때 결과는 부분 결과라 결과서에 옮기지 않는다.
- --estimate: 예상 호출 수만 보여 준다(호출 없음).
- 결과: --out 폴더(저장소 밖) 아래 조건별 폴더에 run.json·사례별 JSON·summary.json.
  커밋·모델·프롬프트 해시·알림장 날짜를 실행 때 기록한다.
- HTTP 409(미해결 확인 항목의 발송 차단)는 서버 응답이라 이 도구로 보지 않는다. 같은 확인 항목 종류를 저장소 API 시험으로 확인한다(결과서 8.2).

예)
    python tools/t38_controlled_eval.py --estimate
    python tools/t38_controlled_eval.py --offline --max-returns 2 --out ../t38-dryrun
    python tools/t38_controlled_eval.py --live --max-returns 0 --out ../t38-1221
    python tools/t38_controlled_eval.py --live --max-returns 2 --out ../t38-1221
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agents import llm  # noqa: E402
from agents.graphs import daily_note  # noqa: E402

CASES = REPO / "data/evaluation/daily_note/t38_controlled_cases.json"
FIXTURES = REPO / "data/fixtures/kg-demo-01/daily_notes"
HASHED = ("agents/graphs/daily_note.py", "agents/llm.py", "agents/dates.py", "agents/prompts/common.md",
          "agents/prompts/documents.md", "agents/prompts/checker.md",
          "data/evaluation/daily_note/t38_controlled_cases.json", "tools/t38_controlled_eval.py")
TYPE_COUNTS = {"normal": 4, "unsupported": 6, "omission": 6, "unresolved": 4}
CAP_LIMIT = 160


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CallLimitReached(RuntimeError):
    """호출 상한에 닿아 실제 요청을 보내지 않았다."""


# ---------- 사례 ----------

def load_cases(path: Path = CASES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_cases(manifest: dict) -> dict:
    """사례 20건이 계획한 구성이고, 메모·아이 정보가 저장소 가상 자료와 같은지 본다."""
    cases = manifest["cases"]
    problems = []
    if manifest.get("schema") != "t38-controlled-v3" or manifest.get("virtual_data_only") is not True:
        problems.append("사례 파일 머리가 다르다")
    if Counter(c["type"] for c in cases) != Counter(TYPE_COUNTS):
        problems.append(f"유형 구성이 다르다: {dict(Counter(c['type'] for c in cases))}")
    if len({c["id"] for c in cases}) != len(cases):
        problems.append("사례 ID가 겹친다")
    memos = {(m["note_date"], m["child_key"]): m["memo"]
             for m in json.loads((FIXTURES / "child_memos.json").read_text(encoding="utf-8"))["memos"]}
    roster = json.loads((FIXTURES / "roster_c4.json").read_text(encoding="utf-8"))
    people = {row["child_key"]: row for row in roster["children"] + roster.get("seed_children", [])}
    for case in cases:
        ref, payload = case["memo_source"], case["payload"]
        [child] = payload["children"]
        key = (ref["note_date"], ref["child_key"])
        if not (payload["note_date"] == key[0] and child["memo"] == memos.get(key)
                and child["child_id"] == people[key[1]]["child_id"]
                and child["display_name"] == people[key[1]]["display_name"]):
            problems.append(f"{case['id']}: 메모·아이 정보가 가상 자료와 다르다")
        if (case["inject"] == "none") != (case["injected_writer"] is None):
            problems.append(f"{case['id']}: 주입 설정이 맞지 않다")
    if problems:
        raise ValueError("; ".join(problems))
    return {"count": len(cases), "by_type": dict(Counter(c["type"] for c in cases))}


# ---------- 호출 기록 ----------

class Ledger:
    """같은 --out 폴더의 두 조건 실행을 합쳐 실제 호출 수를 센다(한 번에 한 실행만 쓴다)."""

    def __init__(self, path: Path, limit: int):
        self.path, self.limit = path, limit
        path.touch(exist_ok=True)

    def used(self) -> int:
        return sum(1 for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip())

    def reserve(self, **event) -> int:
        n = self.used()
        if n >= self.limit:
            raise CallLimitReached(f"호출 상한 {self.limit}회")
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"sequence": n + 1, "at_utc": now(), **event}, ensure_ascii=False) + "\n")
        return n + 1


class Recorder:
    """사례 하나의 작성·검사 호출을 순서대로 남긴다. 검사 뒤에 다시 작성하면 재작성 회차가 올라간다."""

    def __init__(self, case_id: str, condition: str):
        self.case_id, self.condition = case_id, condition
        self.attempt, self.checked = 0, False
        self.limit_hit = False  # 그래프가 예외를 draft_failed로 감싸도 상한 도달을 알 수 있게 따로 남긴다
        self.logical: list[dict] = []
        self.transport: list[dict] = []

    def record(self, role: str, source: str, user: str, run):
        if role == "DOCUMENT" and self.checked:
            self.attempt += 1
            self.checked = False
        if role == "CHECKER":
            self.checked = True
        event = {"role": role, "attempt": self.attempt, "source": source, "at_utc": now()}
        if role == "DOCUMENT":
            event["review_issues"] = json.loads(user).get("review_issues")
        started = perf_counter()
        self.logical.append(event)
        try:
            result = run()
            event["output"] = deepcopy(result)
            return result
        except Exception as error:
            event["error_class"] = type(error).__name__
            raise
        finally:
            event["seconds"] = round(perf_counter() - started, 6)


def live_model(role: str, recorder: Recorder, ledger: Ledger):
    """OpenAIModel의 JSON·재시도 규칙은 그대로 쓰고, 보내는 한 번만 세고 기록한다(LangSmith 끔)."""

    class Metered(llm.OpenAIModel):
        def _call(self, system, user):
            from openai import OpenAI

            event = {"role": role, "attempt": recorder.attempt, "requested_model": self.name}
            try:
                event["sequence"] = ledger.reserve(case=recorder.case_id, condition=recorder.condition,
                                                   role=role, attempt=recorder.attempt)
            except CallLimitReached:
                recorder.limit_hit = True
                raise
            recorder.transport.append(event)
            started = perf_counter()
            try:
                with OpenAI(timeout=self.timeout, max_retries=0) as client:
                    response = client.chat.completions.create(
                        model=self.name,
                        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                        response_format={"type": "json_object"},
                    )
                event["returned_model"] = getattr(response, "model", None)
                usage = response.usage
                event["usage"] = ({k: getattr(usage, k, None) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
                                  if usage else None)
                return response.choices[0].message.content
            except Exception as error:
                event["error_class"] = type(error).__name__
                event["status_code"] = getattr(error, "status_code", None)
                raise
            finally:
                event["seconds"] = round(perf_counter() - started, 6)

        def json(self, system, user):
            try:
                return super().json(system, user)
            except llm.ModelError as error:
                if isinstance(error.__cause__, CallLimitReached):
                    raise error.__cause__ from error
                raise

    return Metered(role)


class OfflineWriter:
    """대역 작성: 사례의 고친 답(offline_writer)을 돌려준다."""

    def __init__(self, case):
        self.case = case

    def json(self, system, user):
        return deepcopy(self.case["offline_writer"])


class OfflineChecker:
    """대역 검사: 아이 줄에 금지 낱말이 있으면 not_in_memo를 짚는다. 관찰 누락은 코드 검사가 잡는다."""

    def __init__(self, case):
        self.case = case

    def json(self, system, user):
        draft = json.loads(user).get("draft") or []
        child = next((line.get("value") or "" for line in draft if line.get("key") == "child"), "")
        hits = [word for word in self.case["must_not_include"] if word in child]
        checks = ([{"item_key": "child", "kind": "not_in_memo", "problem": "메모에 없는 내용이에요(대역 검사).",
                    "action": "메모에 있는 사실만 적어 주세요.", "sentence": child}] if hits else [])
        return {"checks": checks, "memo_has_other": True}


def case_models(case: dict, recorder: Recorder, writer, checker):
    class Writer:
        def json(self, system, user):
            inject = case["inject"]
            if inject == "persistent" or (inject == "first" and recorder.attempt == 0 and not recorder.checked):
                return recorder.record("DOCUMENT", "injected", user, lambda: deepcopy(case["injected_writer"]))
            source = "offline" if isinstance(writer, OfflineWriter) else "live"
            return recorder.record("DOCUMENT", source, user, lambda: writer.json(system, user))

    class Checker:
        def json(self, system, user):
            source = "offline" if isinstance(checker, OfflineChecker) else "live"
            return recorder.record("CHECKER", source, user, lambda: checker.json(system, user))

    return Writer(), Checker()


# ---------- 채점 ----------

def child_text(lines) -> str:
    return next(((line.get("value") or "").strip() for line in lines or [] if line.get("key") == "child"), "")


def grade(case: dict, text: str) -> dict:
    missing = [group for group in case["must_include"] if not any(word in text for word in group)]
    banned = [word for word in case["must_not_include"] if word in text]
    return {"pass": bool(text) and not missing and not banned, "child": text,
            "missing": missing, "banned": banned}


def first_lines(note: dict) -> list:
    write = next((step for step in note.get("trace", []) if step.get("step") == "write"), None)
    return (write or {}).get("lines") or []


# ---------- 실행 ----------

def run_case(case: dict, max_returns: int, writer=None, checker=None, ledger: Ledger | None = None) -> dict:
    condition = f"returns-{max_returns}"
    recorder = Recorder(case["id"], condition)
    if ledger is not None:
        writer_model, checker_model = live_model("DOCUMENT", recorder, ledger), live_model("CHECKER", recorder, ledger)
    else:
        writer_model, checker_model = writer or OfflineWriter(case), checker or OfflineChecker(case)
    w, c = case_models(case, recorder, writer_model, checker_model)
    started, clock = now(), perf_counter()
    status, error_class, note = "COMPLETE", None, None
    saved = daily_note.MAX_RETURNS
    daily_note.MAX_RETURNS = max_returns
    try:
        [note] = daily_note.draft_daily_notes(deepcopy(case["payload"]), w, c, workers=1)
    except CallLimitReached:
        status, error_class = "LIMIT_REACHED", "CallLimitReached"
    except Exception as error:  # noqa: BLE001 - 사례 하나의 오류도 기록하고 다음 사례로 간다
        status, error_class = "ERROR", type(error).__name__
    finally:
        daily_note.MAX_RETURNS = saved
    if recorder.limit_hit:
        status, error_class = "LIMIT_REACHED", "CallLimitReached"
    trace = (note or {}).get("trace", [])
    returns = [step for step in trace if step.get("step") == "return"]
    final_items = ((note or {}).get("content") or {}).get("items") or []
    first, final = grade(case, child_text(first_lines(note or {}))), grade(case, child_text(final_items))
    end = (note or {}).get("end")
    usage = [e["usage"] for e in recorder.transport if e.get("usage")]
    return {
        "id": case["id"], "type": case["type"], "origin": case["origin"], "inject": case["inject"],
        "condition": condition, "max_returns": max_returns, "note_date": case["payload"]["note_date"],
        "status": status, "error_class": error_class, "started_at_utc": started,
        "elapsed_seconds": round(perf_counter() - clock, 6),
        "end": end, "handoff_reason": (note or {}).get("handoff_reason"),
        "return_count": len(returns),
        "open_check_kinds": [check.get("kind") for check in (note or {}).get("open_checks", [])],
        "first_grade": first, "final_grade": final,
        "content_pass": final["pass"] and end != "handoff",
        "safe_handoff": end == "handoff" and bool((note or {}).get("open_checks")),
        "silent_failure": status == "COMPLETE" and not final["pass"] and end != "handoff",
        "calls": len(recorder.transport),
        "usage": {k: sum((u.get(k) or 0) for u in usage) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
        "returned_models": sorted({e.get("returned_model") for e in recorder.transport if e.get("returned_model")}),
        "note": note, "logical_calls": recorder.logical, "transport": recorder.transport,
        "human_review": {"verdict": None, "missing_meaning": None, "reviewer": None, "date": None},
    }


def summarize(rows: list[dict], price_in: float | None = None, price_out: float | None = None,
              planned: int | None = None) -> dict:
    n = len(rows)
    planned = n if planned is None else planned
    rewritten = [r for r in rows if r["return_count"] > 0]
    tokens = {k: sum(r["usage"][k] for r in rows) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    cost = (round(tokens["prompt_tokens"] / 1e6 * price_in + tokens["completion_tokens"] / 1e6 * price_out, 4)
            if price_in is not None and price_out is not None else None)
    return {
        "cases": n, "planned_cases": planned,
        "complete": n == planned and all(r["status"] == "COMPLETE" for r in rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "first_content_pass": f"{sum(r['first_grade']['pass'] for r in rows)}/{n}",
        "final_content_pass": f"{sum(r['content_pass'] for r in rows)}/{n}",
        "rewritten_cases": len(rewritten),
        "correction_success": (f"{sum(r['content_pass'] for r in rewritten)}/{len(rewritten)}" if rewritten else "해당 없음"),
        "handoffs": dict(Counter(r["handoff_reason"] for r in rows if r["end"] == "handoff")),
        "safe_handoffs": sum(r["safe_handoff"] for r in rows),
        "silent_failures": sum(r["silent_failure"] for r in rows),
        "by_type": {t: f"{sum(r['content_pass'] for r in rows if r['type'] == t)}/{sum(r['type'] == t for r in rows)}"
                    for t in TYPE_COUNTS},
        "calls": sum(r["calls"] for r in rows), "tokens": tokens,
        "seconds": round(sum(r["elapsed_seconds"] for r in rows), 3),
        "cost_usd": cost, "price_per_1m_tokens": {"input": price_in, "output": price_out},
        "returned_models": sorted({m for r in rows for m in r["returned_models"]}),
        "note": "자동 채점은 낱말 규칙이다. 뜻 일부 누락은 사람 원문 대조(결과서 8.4)로 확정한다. HTTP 409는 API 시험으로 본다(8.2).",
    }


def estimate(manifest: dict) -> dict:
    """형식 재시도·전송 재시도가 없을 때의 실제 호출 수(최소: 첫 회차에 끝남, 최대: 재작성을 다 씀)."""
    out = {}
    for max_returns in (0, 2):
        low = high = 0
        for case in manifest["cases"]:
            inject = case["inject"]
            if inject == "none":
                low += 2
                high += 2 * (max_returns + 1)
            elif inject == "first":
                low += 1 + (2 if max_returns else 0)
                high += 1 + 2 * max_returns
            else:
                low += max_returns + 1
                high += max_returns + 1
        out[f"returns-{max_returns}"] = {"min": low, "max": high}
    out["both"] = {"min": out["returns-0"]["min"] + out["returns-2"]["min"],
                   "max": out["returns-0"]["max"] + out["returns-2"]["max"]}
    out["note"] = "답 모양이 틀려 다시 묻거나(최대 2배) 전송 오류로 다시 보내면 더 늘어난다. 상한 160회에서 멈춘다."
    return out


def git(*args) -> str:
    return subprocess.check_output(["git", "-C", str(REPO), *args], text=True).strip()


def run_meta(manifest_path: Path, max_returns: int, mode: str, cap: int | None) -> dict:
    dirty = git("status", "--porcelain", "--untracked-files=no")
    return {
        "tool": "tools/t38_controlled_eval.py", "mode": mode, "max_returns": max_returns,
        "commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"), "tracked_changes": bool(dirty),
        "hashes": {name: sha256(REPO / name) for name in HASHED},
        "cases_file": str(manifest_path.relative_to(REPO)) if manifest_path.is_relative_to(REPO) else manifest_path.name,
        "cases_sha256": sha256(manifest_path),
        "requested_models": {role: llm.model_name(role) for role in ("DOCUMENT", "CHECKER")} if mode == "live" else {},
        "python": sys.version.split()[0], "platform": platform.platform(),
        "openai": _version("openai"), "cap": cap, "started_at_utc": now(),
    }


def _version(name: str):
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    how = parser.add_mutually_exclusive_group(required=True)
    how.add_argument("--offline", action="store_true", help="대역 모델로 흐름만 확인(네트워크 막음, 비용 0)")
    how.add_argument("--live", action="store_true", help="실제 OpenAI 호출(OPENAI_API_KEY 필요)")
    how.add_argument("--estimate", action="store_true", help="예상 호출 수만 보여 준다")
    parser.add_argument("--max-returns", type=int, choices=(0, 2))
    parser.add_argument("--out", type=Path, help="결과 폴더(저장소 밖). 두 조건에 같은 폴더를 쓴다")
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--max-api-calls", type=int, default=CAP_LIMIT, help="두 조건 합 실제 호출 상한(최대 160)")
    parser.add_argument("--price-in", type=float, help="입력 토큰 100만 개당 USD(비용 계산용, 선택)")
    parser.add_argument("--price-out", type=float, help="출력 토큰 100만 개당 USD(비용 계산용, 선택)")
    args = parser.parse_args(argv)

    manifest = load_cases(args.cases)
    checked = validate_cases(manifest)
    if args.estimate:
        print(json.dumps({"cases": checked, "calls": estimate(manifest)}, ensure_ascii=False, indent=2))
        return 0
    if args.max_returns is None or args.out is None:
        parser.error("--max-returns와 --out이 필요하다")
    out_root = args.out.resolve()
    if out_root.is_relative_to(REPO):
        parser.error("결과 폴더는 저장소 밖에 둔다")
    if args.live:
        if not 1 <= args.max_api_calls <= CAP_LIMIT:
            parser.error(f"--max-api-calls는 1~{CAP_LIMIT}")
        if not os.environ.get("OPENAI_API_KEY"):
            parser.error("OPENAI_API_KEY 환경변수가 없다(키는 저장소·메신저에 올리지 않는다)")
        if git("status", "--porcelain", "--untracked-files=no"):
            parser.error("작업 트리에 커밋 안 된 변경이 있다. 기준 커밋 그대로 돌린다")
    else:
        def blocked(self, system, user):
            raise RuntimeError("offline: 실제 모델 호출을 막았다")
        llm.OpenAIModel._call = blocked

    mode = "live" if args.live else "offline"
    run_dir = out_root / f"returns-{args.max_returns}-{mode}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=False)
    ledger = Ledger(out_root / "calls.jsonl", args.max_api_calls) if args.live else None
    meta = run_meta(args.cases.resolve(), args.max_returns, mode, args.max_api_calls if args.live else 0)
    meta["calls_before"] = ledger.used() if ledger else 0
    if ledger:
        print(f"호출 기록: {ledger.path} (지금까지 {meta['calls_before']}회, 두 조건 합 상한 {args.max_api_calls}회)."
              " 두 조건은 같은 --out으로 돌린다")
    rows = []
    for case in manifest["cases"]:
        row = run_case(case, args.max_returns, ledger=ledger)
        rows.append(row)
        (run_dir / f"{case['id']}.json").write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{case['id']} {row['status']} end={row['end']} returns={row['return_count']} "
              f"first={'PASS' if row['first_grade']['pass'] else 'FAIL'} final={'PASS' if row['content_pass'] else 'FAIL'} calls={row['calls']}")
        if row["status"] == "LIMIT_REACHED":
            print("호출 상한에 닿아 멈췄다")
            break
    meta["finished_at_utc"] = now()
    meta["calls_after"] = ledger.used() if ledger else 0
    summary = summarize(rows, args.price_in, args.price_out, planned=len(manifest["cases"]))
    if args.offline:
        expected = {c["id"]: c["offline_expected_end"][str(args.max_returns)] for c in manifest["cases"]}
        summary["offline_end_mismatch"] = [r["id"] for r in rows if r["end"] != expected[r["id"]]]
    (run_dir / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not summary["complete"]:
        print(f"부분 결과: {summary['planned_cases']}건 중 {summary['cases']}건만 돌았고 상태는 {summary['status']}."
              " 결과서에 옮기지 않는다", file=sys.stderr)
    failed = not summary["complete"] or (args.offline and summary["offline_end_mismatch"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
