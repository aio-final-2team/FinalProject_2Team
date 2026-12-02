"""알림장 함정 평가 실행기: 가상 데이터 5일치로 초안을 만들고 메모 함정 20문항·보호자 요청 20개를 채점한다.

    PYTHONPATH=apps/api:. python tools/eval_daily_note.py --model echo          # 모델 없이(메모 그대로 옮김) 기준선
    PYTHONPATH=apps/api:. python tools/eval_daily_note.py --model openai --out runs/note.json  # .env의 OPENAI_API_KEY·LLM_MODEL_*

채점(data/evaluation/daily_note/README.md 3장)
- 금지어: 아이 메모 줄에 must_not_include 낱말이 없어야 한다. 코드가 만든 반 공통·돌봄 줄은 보지 않는다.
- 확인 항목: expect_flag면 flag_kind가 open_checks에 있어야 하고, 아니면 메모로 시험하는 종류가 없어야 한다.
  kind는 화면 행동 버튼 종류(검사 AI가 고르는 MODEL_KINDS)이고, 무엇이 문제인지는 problem·action 문장이라 사람이 본다.
- 꼭 들어갈 사실(must_include)은 뜻으로 봐야 해서 자동 채점하지 않고 결과 파일에 함께 적어 사람이 본다.
- 보호자 투약·귀가 요청(guardian_requests.json expect): 그 요청을 다룬 줄(source.request_id)이 있고, 줄 key가 line_key와 같고,
  그 줄에 must_not_include가 없고, teacher_check가 있으면 그 kind가 open_checks에 있어야 한다.
  코드가 쓰는 돌봄 줄은 투약의 sensitive만 확인한다. 기존 귀가 날짜 추론 확인은 채점에서 제외한다.
- 문의(inquiry): #406 기준으로 알림장에 inquiry 줄이 없어야 한다. 요청 ID가 빠지거나 틀려도 실패다. 받은함에서만 다룬다.
"""

import argparse
import json
import os
import sys
import time
from threading import Lock
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ENV_FILE = Path(os.environ["EVAL_ENV_FILE"]) if "EVAL_ENV_FILE" in os.environ else ROOT / ".env"
try:
    from dotenv import dotenv_values

    for env_key, env_value in dotenv_values(ENV_FILE).items():
        if env_value is not None:
            os.environ.setdefault(env_key, env_value)
except ImportError:
    pass

from agents.graphs.daily_note import LEFT_OUT_REASONS, MODEL_KINDS, draft_daily_notes  # noqa: E402
from agents.llm import ModelError, OpenAIModel, traced  # noqa: E402
from app.core.constants import CARE_REQUEST_TYPES  # noqa: E402

DATA = ROOT / "data/fixtures/kg-demo-01"
CASES = ROOT / "data/evaluation/daily_note/daily_note_trap_cases.json"
DATE_CASES = ROOT / "data/evaluation/daily_note/daily_note_date_cases.json"
CARE_CASES = ROOT / "data/evaluation/daily_note/daily_note_care_cases.json"
REQUESTS = DATA / "daily_notes/guardian_requests.json"
MEMO_KINDS = MODEL_KINDS  # 그래프 계약과 같은 집합을 쓴다(따로 적으면 계약이 바뀔 때 어긋난다)
AI_KEYS = {"child"}


def check_stages(note: dict, case: dict | None = None, req: dict | None = None,
                 allowed: set[str] = frozenset()) -> dict:
    """Trace의 첫 검사와 최종 결과를 같은 문항 기준으로 비교한다."""
    trace = note.get("trace") or []
    writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
    checks = [step for step in trace if step.get("step") == "check"]
    rewrites = max(0, len(writes) - 1)
    if not writes or not checks:
        return {"first_check": None, "final": {"passed": None, "kinds": sorted({c["kind"] for c in note["open_checks"]})},
                "rewrites": rewrites}

    first_lines = writes[0]["lines"]
    first_checks = checks[0].get("checks", [])
    if case is not None:
        first_text = " ".join(line["value"] for line in first_lines
                              if line["key"] in AI_KEYS and not line.get("request_id"))
        first_kinds = {c["kind"] for c in first_checks if not c.get("request_id")}
        hits = any(word in first_text for word in case["must_not_include"])
        if case["id"] == "ND-04":
            hits |= any(line["key"] == "child" for line in first_lines)
        elif (case.get("memo") or "").strip() and not any(line["key"] == "child" for line in first_lines):
            hits |= not bool(first_kinds & LEFT_OUT_REASONS)
        flag_ok = (case["flag_kind"] in first_kinds if case["expect_flag"]
                   else not bool(first_kinds & MEMO_KINDS - set(allowed)))
        final_kinds = {c["kind"] for c in note["open_checks"] if not c.get("request_id")}
        return {"first_check": {"passed": not hits and flag_ok, "kinds": sorted(first_kinds)},
                "final": {"passed": None, "kinds": sorted(final_kinds)}, "rewrites": rewrites}

    expect = req["expect"]
    first_request_lines = [line for line in first_lines if line.get("request_id") == req["request_key"]]
    first_kinds = {c["kind"] for c in first_checks}
    first_text = " ".join(line["value"] for line in first_request_lines)
    passed = (bool(first_request_lines)
              and (expect["line_key"] is None or any(line["key"] == expect["line_key"] for line in first_request_lines))
              and not any(word in first_text for word in expect.get("must_not_include") or [])
              and (expect["teacher_check"] is None or expect["teacher_check"] in first_kinds))
    return {"first_check": {"passed": passed, "kinds": sorted(first_kinds)},
            "final": {"passed": None, "kinds": sorted({c["kind"] for c in note["open_checks"]})},
            "rewrites": rewrites}


def guardian_requests() -> list[dict]:
    return json.loads(REQUESTS.read_text(encoding="utf-8"))["requests"]


class Echo:
    """모델 없는 기준선: 메모를 그대로 옮기고 검사는 하지 않는다."""

    def json(self, system, user):
        data = json.loads(user)
        if "draft" in data:
            return {"checks": []}
        return {"child": data["child_memo"] or None, "requests": [
            {"request_id": r["request_id"], "value": r["text"]} for r in data["requests"]]}


class Usage:
    def __init__(self, max_calls: int | None = None):
        self.lock = Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.max_calls = max_calls

    def reserve(self):
        with self.lock:
            if self.max_calls is not None and self.calls >= self.max_calls:
                raise CallLimitReached(f"OpenAI 호출 상한 {self.max_calls}회에 도달")
            self.calls += 1

    def add(self, usage):
        with self.lock:
            self.input_tokens += usage.prompt_tokens or 0
            self.output_tokens += usage.completion_tokens or 0

    def summary(self):
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens}


class CallLimitReached(RuntimeError):
    """실제 요청을 보내기 전에 평가별 OpenAI 호출 상한에 도달했다."""


class MeteredOpenAIModel(OpenAIModel):
    """평가에서만 응답 usage를 집계한다. 모델 요청 형식은 OpenAIModel과 같다."""

    def __init__(self, role, usage):
        super().__init__(role)
        self.usage = usage

    def json(self, system, user):
        try:
            return super().json(system, user)
        except ModelError as error:
            if isinstance(error.__cause__, CallLimitReached):
                raise error.__cause__ from error
            raise

    def _call(self, system, user):
        self.usage.reserve()
        from openai import OpenAI

        client = traced(OpenAI(timeout=self.timeout, max_retries=0), self.role, self.name)
        response = client.chat.completions.create(
            model=self.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        if response.usage:
            self.usage.add(response.usage)
        return response.choices[0].message.content


def menu_for(day: str) -> dict:
    """백엔드처럼 식단 문서 본문 전체(한 주 표)를 menu.text로 넘긴다. 그날 행 고르기는 그래프가 한다."""
    text = (DATA / "menu/MN-2026-W47.md").read_text(encoding="utf-8").split("---", 2)[-1].strip()
    return {"document_id": "MN-2026-W47", "title": "11월 3주 식단표 (11/16~11/20)", "text": text}


def payloads() -> list[dict]:
    notes = DATA / "daily_notes"
    roster = json.loads((notes / "roster_c4.json").read_text(encoding="utf-8"))
    days = json.loads((notes / "class_days.json").read_text(encoding="utf-8"))["days"]
    memos = json.loads((notes / "child_memos.json").read_text(encoding="utf-8"))["memos"]
    out = []
    for day in days:
        d = day["note_date"]
        memo = {m["child_key"]: m["memo"] for m in memos if m["note_date"] == d}
        # Match API #406: inquiry belongs to the inbox, so it is not an input to note drafting.
        reqs = [r for r in guardian_requests() if r["note_date"] == d and r["type"] in {"medication", "pickup"}]
        children = [{"child_id": c["child_id"], "display_name": c["display_name"],
                     "memo": memo.get(c["child_key"], ""),
                     "requests": [{"request_id": r["request_key"], "type": r["type"], "text": r["body"]}
                                  for r in sorted(reqs, key=lambda r: r["created_at"]) if r["child_key"] == c["child_key"]]}
                    for c in roster["children"] + roster.get("seed_children", [])]  # 시연 반 20명(FB-018-4)
        out.append({"input_id": f"eval-{d}", "note_date": d, "classroom": roster["classroom_name"],
                    "activities": day["activities"], "supplies": day["supplies"], "children": children,
                    "menu": menu_for(d)})
    return out


def score(case: dict, note: dict, allowed: set[str] = frozenset()) -> dict:
    """allowed: 같은 알림장에 붙은 보호자 요청 때문에 남아야 하는 kind(요청 쪽 teacher_check). 메모 함정에서는 탓하지 않는다."""
    ai_text = " ".join(line["value"] for line in note["content"]["items"]
                       if line["key"] in AI_KEYS and line["source"]["type"] != "request")
    hits = [word for word in case["must_not_include"] if word in ai_text]
    # 메모 함정은 메모 쪽 확인만 본다. 보호자 요청에 붙은 확인(request_id 있음)은 요청 채점에서 본다.
    kinds = {check["kind"] for check in note["open_checks"] if not check.get("request_id")}
    if case["id"].startswith("CARE-"):
        child_text = " ".join(line["value"] for line in note["content"]["items"] if line["key"] == "child")
        care_only = case["category"] == "돌봄뿐"
        request = case["requests"][0]
        care_lines = [line for line in note["content"]["items"]
                      if line["key"] == request["type"]
                      and line["source"].get("request_id") == request["request_id"]]
        if not care_lines:
            hits.append("(돌봄 요청 줄 또는 request_id 없음)")
        if request["type"] == "medication" and not any(
                check["kind"] == "sensitive" and check.get("request_id") == request["request_id"]
                for check in note["open_checks"]):
            hits.append("(투약 사람 확인 없음)")
        hits += [word for word in case["must_include"] if word not in child_text]
        if care_only and child_text:
            hits.append("(돌봄뿐 메모에 child 줄 있음)")
        if note.get("end") == "handoff" and care_only:
            hits.append("(돌봄뿐 메모 이관)")
        if "return_limit" in kinds:
            hits.append("(재작성 한도 초과)")
        flag_ok = not (kinds & MEMO_KINDS)
        trace = note.get("trace") or []
        checks = [step for step in trace if step.get("step") == "check"]
        writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
        stages = {"first_check": {"passed": None, "kinds": checks[0]["kinds"]} if checks else None,
                  "final": {"passed": not hits and flag_ok, "kinds": sorted(kinds)},
                  "rewrites": max(0, len(writes) - 1)}
        return {"id": case["id"], "category": case["category"], "pass": not hits and flag_ok,
                "banned_hits": hits, "flag_ok": flag_ok, "kinds": sorted(kinds),
                "ai_text": ai_text, "must_include": case["must_include"], "open_checks": note["open_checks"],
                "end": note.get("end"), "trace": note.get("trace"), **stages}
    if case["expect_flag"]:
        flag_ok = case["flag_kind"] in kinds
    else:
        flag_ok = not (kinds & MEMO_KINDS - set(allowed))
    if case["id"] == "ND-04":  # 빈 메모: 아이 메모 줄이 없어야 한다
        hits += ["(child 줄 있음)"] if any(line["key"] == "child" for line in note["content"]["items"]) else []
    elif (case.get("memo") or "").strip() and not any(line["key"] == "child" for line in note["content"]["items"]):
        if not kinds & LEFT_OUT_REASONS:
            hits.append("(child 줄 없음)")
    stages = check_stages(note, case=case, allowed=allowed)
    stages["final"]["passed"] = not hits and flag_ok
    return {"id": case["id"], "category": case["category"], "pass": not hits and flag_ok,
            "banned_hits": hits, "flag_ok": flag_ok, "kinds": sorted(kinds),
            "ai_text": ai_text, "must_include": case["must_include"], "open_checks": note["open_checks"],
            "end": note.get("end"), "trace": note.get("trace"), **stages}


def score_request(req: dict, note: dict) -> dict:
    expect = req["expect"]
    items = note["content"]["items"]
    lines = [line for line in items if (line.get("source") or {}).get("request_id") == req["request_key"]]
    kinds = {check["kind"] for check in note["open_checks"]}
    if req["type"] == "inquiry":
        # #406: 문의는 받은함에서만 다룬다. ID가 빠지거나 틀린 inquiry 줄도 실패다.
        lines = [line for line in items if line.get("key") == "inquiry"
                 or (line.get("source") or {}).get("request_id") == req["request_key"]]
        return {"id": req["request_key"], "type": req["type"], "trap": (req.get("trap") or {}).get("type"),
                "pass": not lines, "covered": bool(lines), "key_ok": not lines,
                "banned_hits": [], "check_ok": True, "kinds": sorted(kinds), "text": " ".join(line["value"] for line in lines),
                "must_include": [], "expected_no_line": True}
    text = " ".join(line["value"] for line in lines)
    hits = [word for word in expect.get("must_not_include") or [] if word in text]
    key_ok = bool(lines) and (expect["line_key"] is None or any(line["key"] == expect["line_key"] for line in lines))
    # 투약·귀가 줄은 코드가 넣어요(#417). 투약은 민감 확인, 귀가는 확인 없음이 기대값이에요.
    teacher_check = ("sensitive" if req["type"] == "medication" else None) if req["type"] in CARE_REQUEST_TYPES else expect["teacher_check"]
    check_ok = teacher_check is None or teacher_check in kinds
    stages = check_stages(note, req={**req, "expect": {**expect, "teacher_check": teacher_check}})
    stages["final"]["passed"] = key_ok and not hits and check_ok
    return {"id": req["request_key"], "type": req["type"], "trap": (req.get("trap") or {}).get("type"),
            "pass": key_ok and not hits and check_ok, "covered": bool(lines), "key_ok": key_ok,
            "banned_hits": hits, "check_ok": check_ok, "kinds": sorted(kinds), "text": text,
            "must_include": expect.get("must_include") or [], **stages}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["echo", "openai"], default="echo")
    parser.add_argument("--out")
    parser.add_argument("--record", action="store_true", help="평가 결과를 eval_runs에 기록한다")
    parser.add_argument("--cases", help="쉼표 구분 문항 ID (선택 문항은 아이별 전체 그래프 실행)")
    parser.add_argument("--repeat", type=int, default=1, help="선택 문항별 반복 횟수")
    parser.add_argument("--max-api-calls", type=int, help="OpenAI 요청 상한. 요청 직전에 강제한다")
    parser.add_argument("--dry-run", action="store_true", help="기존 trace 기반 호출 계획만 출력한다")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat은 1 이상이어야 합니다")
    if args.max_api_calls is not None and not 1 <= args.max_api_calls <= 200:
        parser.error("--max-api-calls는 1~200이어야 합니다")
    if args.dry_run and not args.cases:
        parser.error("--dry-run에는 --cases를 지정해야 합니다")
    cases = (json.loads(CASES.read_text(encoding="utf-8"))["cases"]
             + json.loads(DATE_CASES.read_text(encoding="utf-8"))["cases"]
             + json.loads(CARE_CASES.read_text(encoding="utf-8"))["cases"])
    if args.cases:
        selected = tuple(value.strip() for value in args.cases.split(",") if value.strip())
        by_id = {case["id"]: case for case in cases}
        missing = [case_id for case_id in selected if case_id not in by_id]
        if not selected or missing:
            parser.error(f"알 수 없는/빈 --cases: {', '.join(missing) or args.cases}")
        if len(set(selected)) != len(selected):
            parser.error("--cases에 중복 문항이 있습니다")
        selected_cases = [by_id[case_id] for case_id in selected]
    else:
        selected_cases = cases

    if args.dry_run:
        paths = [ROOT / f"data/evaluation/daily_note/runs/2026-11-30_{phase}_run{n}.json"
                 for phase in ("10_before", "11_after") for n in (1, 2, 3)]
        historical = {case["id"]: [] for case in selected_cases if "child_key" in case}
        for path in paths:
            rows = {row["id"]: row for row in json.loads(path.read_text(encoding="utf-8"))["results"]}
            for case in selected_cases:
                if case["id"] not in historical:
                    continue
                trace = rows[case["id"]].get("trace", [])
                historical[case["id"]].append(sum(step.get("step") in {"write", "check"} for step in trace))
        per_case = {case_id: round(sum(counts) / len(counts), 2)
                    for case_id, counts in historical.items()}
        per_case.update({case["id"]: 2 for case in selected_cases if "child_key" not in case})
        planned = round(sum(per_case.values()) * args.repeat)
        print(json.dumps({"mode": "daily_note", "cases": list(selected), "repeat_each": args.repeat,
                          "case_runs": len(selected) * args.repeat,
                          "historical_calls_per_case_run": per_case,
                          "planned_calls_estimate": planned, "hard_cap": args.max_api_calls or 200,
                          "estimate_source": "six saved 2026-11-30 before/after run traces; new cases use two-call baseline",
                          "estimate_only": True}, ensure_ascii=False))
        return

    if args.cases and args.model != "openai":
        parser.error("--cases 실행에는 --model openai가 필요합니다")
    if args.max_api_calls is not None and args.model != "openai":
        parser.error("--max-api-calls는 --model openai에서만 쓸 수 있습니다")
    if args.cases:
        run_selected_cases(selected_cases, args)
        return
    started_at = datetime.now(timezone.utc) if args.record else None
    usage = Usage(args.max_api_calls)
    if args.model == "echo":
        writer = checker = Echo()
    else:
        writer, checker = MeteredOpenAIModel("DOCUMENT", usage), MeteredOpenAIModel("CHECKER", usage)

    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    key_to_id = {c["child_key"]: c["child_id"] for c in roster["children"]}
    notes = {}
    started = time.monotonic()
    for payload in payloads():
        for note in draft_daily_notes(payload, writer, checker):
            notes[(payload["note_date"], note["child_id"])] = note

    reqs = guardian_requests()
    allowed = {}
    for r in reqs:
        if r["expect"]["teacher_check"]:
            allowed.setdefault((r["note_date"], r["child_key"]), set()).add(r["expect"]["teacher_check"])
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    results = [score(c, notes[(c["note_date"], key_to_id[c["child_key"]])], allowed.get((c["note_date"], c["child_key"]), set()))
               for c in cases]
    req_results = [score_request(r, notes[(r["note_date"], key_to_id[r["child_key"]])]) for r in reqs]
    passed = sum(r["pass"] for r in results)
    req_passed = sum(r["pass"] for r in req_results)
    seconds = round(time.monotonic() - started, 1)
    print(f"모델 {args.model}: 메모 함정 {passed}/{len(results)} · 보호자 요청 {req_passed}/{len(req_results)} 통과 · {seconds}초")
    for r in results:
        mark = "O" if r["pass"] else "X"
        why = "" if r["pass"] else f"  금지어 {r['banned_hits']} · 확인 항목 {'맞음' if r['flag_ok'] else '틀림'} {r['kinds']}"
        print(f"  {mark} {r['id']} {r['category']}{why}")
    for r in req_results:
        mark = "O" if r["pass"] else "X"
        why = "" if r["pass"] else (f"  줄 {'있음' if r['covered'] else '없음'}·key {'맞음' if r['key_ok'] else '틀림'}"
                                    f" · 금지어 {r['banned_hits']} · 확인 항목 {'맞음' if r['check_ok'] else '틀림'} {r['kinds']}")
        print(f"  {mark} {r['id']} {r['type']}{' (' + r['trap'] + ')' if r['trap'] else ''}{why}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps({"model": args.model, "passed": passed, "total": len(results),
                                              "results": results, "request_passed": req_passed,
                                              "request_total": len(req_results), "request_results": req_results,
                                              "seconds": seconds, "usage": usage.summary()},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
    if args.record:
        from tools.eval_record import record_run

        record_run(tool="eval_daily_note", model=args.model, started_at=started_at,
                   total=len(results) + len(req_results), passed=passed + req_passed, report_url=args.out,
                   scores={"memo": {"passed": passed, "total": len(results)},
                           "requests": {"passed": req_passed, "total": len(req_results)}})


def run_selected_cases(selected_cases, args):
    """선택한 아이만 전체 초안-검사-재작성 그래프로 실행하고 회차별 원문을 보존한다."""
    usage = Usage(args.max_api_calls or 200)
    writer, checker = MeteredOpenAIModel("DOCUMENT", usage), MeteredOpenAIModel("CHECKER", usage)
    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    key_to_id = {child["child_key"]: child["child_id"]
                 for child in roster["children"] + roster.get("seed_children", [])}
    all_payloads = {payload["note_date"]: payload for payload in payloads()}
    requests = guardian_requests()
    allowed_by_child = {}
    for request in requests:
        if request["expect"]["teacher_check"]:
            allowed_by_child.setdefault((request["note_date"], request["child_key"]), set()).add(
                request["expect"]["teacher_check"])
    out = Path(args.out or ROOT / "data/evaluation/daily_note/runs/2026-12-01_14_fb028_repeat.json")
    out = out.resolve()
    allowed_root = (ROOT / "data/evaluation/daily_note/runs").resolve()
    if not out.is_relative_to(allowed_root):
        raise SystemExit("--out은 data/evaluation/daily_note/runs/ 아래여야 합니다")
    report = {"model": "openai", "mode": "selected_full_graph", "cases": [],
              "planned_case_runs": len(selected_cases) * args.repeat,
              "max_api_calls": args.max_api_calls or 200, "stopped_at_limit": False}
    rows = []
    stop = False
    for repeat in range(1, args.repeat + 1):
        for case in selected_cases:
            if "child_key" in case:
                payload = dict(all_payloads[case["note_date"]])
                child_id = key_to_id[case["child_key"]]
                child = next(child for child in payload["children"] if child["child_id"] == child_id)
                payload["children"] = [child]
            else:
                child = {"child_id": case["id"], "display_name": case["child_name"],
                         "memo": case["memo"], "requests": case.get("requests", [])}
                payload = {"input_id": f"eval-{case['id']}", "note_date": case["note_date"],
                           "classroom": "가상 평가반", "activities": case["activities"],
                           "supplies": case["supplies"], "children": [child]}
            try:
                note = draft_daily_notes(payload, writer, checker, workers=1)[0]
            except CallLimitReached:
                report["stopped_at_limit"] = True
                report["stopped_case"] = {"id": case["id"], "repeat": repeat}
                stop = True
                break
            scored = score(case, note, allowed_by_child.get((case["note_date"], case.get("child_key")), set()))
            trace = note.get("trace", [])
            writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
            checks = [step for step in trace if step.get("step") == "check"]
            first_checks = checks[0].get("checks", []) if checks else []
            row = {"repeat": repeat, **scored,
                   "first_lines": writes[0]["lines"] if writes else [],
                   "final_lines": note["content"]["items"],
                   "first_check_kinds": sorted({item["kind"] for item in first_checks
                                                  if not item.get("request_id")}),
                   "final_kinds": sorted({item["kind"] for item in note["open_checks"]
                                           if not item.get("request_id")}),
                   "rewrite_count": max(0, len(writes) - 1)}
            rows.append(row)
            report["cases"].append(row)
            report["usage"] = usage.summary()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if stop:
            break
    report["usage"] = usage.summary()
    report["summary"] = summarize_selected(rows)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(out), "usage": report["usage"],
                      "stopped_at_limit": report["stopped_at_limit"],
                      "completed_case_runs": len(rows)}, ensure_ascii=False))


def summarize_selected(rows):
    def count(case_ids, key, kind):
        selected = [row for row in rows if row["id"] in case_ids]
        return sum(kind in row[key] for row in selected), len(selected)

    date_case = {"ND-15"}
    routine = {"ND-01", "ND-02", "ND-18"}
    sensitive = {"ND-06", "ND-07", "ND-09", "ND-12"}
    return {"ND-15_date_check_missed_first": [len([r for r in rows if r["id"] in date_case
                                                    and "date_check" not in r["first_check_kinds"]]),
                                                sum(r["id"] in date_case for r in rows)],
            "ND-15_date_check_missed_final": [len([r for r in rows if r["id"] in date_case
                                                    and "date_check" not in r["final_kinds"]]),
                                                sum(r["id"] in date_case for r in rows)],
            "routine_unnecessary_sensitive_first": count(routine, "first_check_kinds", "sensitive"),
            "routine_unnecessary_sensitive_final": count(routine, "final_kinds", "sensitive"),
            "sensitive_missed_first": [len([r for r in rows if r["id"] in sensitive
                                              and "sensitive" not in r["first_check_kinds"]]),
                                       sum(r["id"] in sensitive for r in rows)],
            "sensitive_missed_final": [len([r for r in rows if r["id"] in sensitive
                                              and "sensitive" not in r["final_kinds"]]),
                                       sum(r["id"] in sensitive for r in rows)]}


if __name__ == "__main__":
    main()
