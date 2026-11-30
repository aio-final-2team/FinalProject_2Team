"""저장된 첫 초안을 고정하고 검사 AI만 세 조건에서 비교한다. 최대 100회 호출."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from agents.graphs import daily_note  # noqa: E402
from agents.llm import OpenAIModel  # noqa: E402
from tools.eval_daily_note import payloads  # noqa: E402

CASES = ("ND-01", "ND-02", "ND-18", "ND-15")
CONDITIONS = ("A", "B", "C")
MAX_CALLS = 100
SLOTS = (0, 1, 2, 3, 4, 5, 1, 4)  # 여섯 원본을 모두 사용하고, 양쪽 날짜 문장 초안을 한 번씩 더 본다.
RUNS = ROOT / "data/evaluation/daily_note/runs"
OUT = RUNS / "2026-11-30_12_checker_fixed.json"


def checker_section(raw: str) -> str:
    heading = "## 알림장: 메모와 대조한다"
    return raw[raw.index(heading):]


def prompt_versions() -> dict[str, str]:
    def at(ref):
        return subprocess.check_output(
            ["git", "show", f"{ref}:agents/prompts/checker.md"], cwd=ROOT, text=True)

    return {"A": checker_section(at("c33530d")),
            "B": checker_section(at("aba850d")),
            "C": checker_section((ROOT / "agents/prompts/checker.md").read_text(encoding="utf-8"))}


def fixed_drafts() -> dict[str, list[dict]]:
    sources = [f"2026-11-30_{phase}_run{n}.json"
               for phase in ("10_before", "11_after") for n in (1, 2, 3)]
    by_case = {case: [] for case in CASES}
    for source in sources:
        data = json.loads((RUNS / source).read_text(encoding="utf-8"))
        results = {row["id"]: row for row in data["results"]}
        for case in CASES:
            first = next(step for step in results[case]["trace"]
                         if step["step"] == "write" and step["attempt"] == 0)
            lines = [{"key": line["key"], "label": "아이 메모", "value": line["value"],
                      "source": ({"type": "request", "request_id": line["request_id"]}
                                 if line.get("request_id") else {"type": "teacher_input"})}
                     for line in first["lines"]]
            by_case[case].append({"source": source, "lines": lines})
    return {case: [rows[index] for index in SLOTS] for case, rows in by_case.items()}


class CappedChecker(OpenAIModel):
    def __init__(self, cap: int = MAX_CALLS):
        super().__init__("CHECKER", retry_delays=())
        self.cap = cap
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.without_date = False

    def json(self, system, user):
        if self.without_date:
            data = json.loads(user)
            data.pop("note_date", None)
            user = json.dumps(data, ensure_ascii=False)
        return super().json(system, user)

    def _call(self, system, user):
        if self.calls >= self.cap:
            raise RuntimeError(f"OpenAI 호출 상한 {self.cap}회 초과")
        self.calls += 1  # 실패한 요청도 한도에 넣는다.
        from openai import OpenAI

        client = OpenAI(timeout=self.timeout, max_retries=0)
        response = client.chat.completions.create(
            model=self.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        if response.usage:
            self.input_tokens += response.usage.prompt_tokens or 0
            self.output_tokens += response.usage.completion_tokens or 0
        return response.choices[0].message.content


def experiment_plan():
    prompts = prompt_versions()
    drafts = fixed_drafts()
    planned = len(CONDITIONS) * len(CASES) * len(SLOTS)
    if planned > MAX_CALLS:
        raise ValueError(f"계획 {planned}회가 상한 {MAX_CALLS}회를 넘음")
    return prompts, drafts, planned


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="96회 입력 계획만 검증하고 모델은 부르지 않는다")
    args = parser.parse_args()
    prompts, drafts, planned = experiment_plan()
    if args.dry_run:
        print(json.dumps({"planned_calls": planned, "max_calls": MAX_CALLS,
                          "drafts_per_case": {case: len(rows) for case, rows in drafts.items()},
                          "nd15_nonempty": sum(bool(row["lines"]) for row in drafts["ND-15"]),
                          "prompt_hashes": {key: hashlib.sha256(value.encode()).hexdigest()[:12]
                                            for key, value in prompts.items()}}, ensure_ascii=False))
        return

    source_cases = json.loads((ROOT / "data/evaluation/daily_note/daily_note_trap_cases.json").read_text())
    case_meta = {case["id"]: case for case in source_cases["cases"]}
    roster = json.loads((ROOT / "data/fixtures/kg-demo-01/daily_notes/roster_c4.json").read_text())
    child_ids = {child["child_key"]: child["child_id"] for child in roster["children"]}
    inputs = {p["note_date"]: p for p in payloads()}
    checker = CappedChecker()
    report = {"model": checker.name, "planned_calls": planned, "max_calls": MAX_CALLS,
              "sources": [f"2026-11-30_{phase}_run{n}.json" for phase in ("10_before", "11_after")
                          for n in (1, 2, 3)], "slots": list(SLOTS),
              "conditions": {"A": "날짜 없음 + c33530d v0.3", "B": "날짜 있음 + aba850d v0.4",
                             "C": "날짜 있음 + 현재 v0.5"},
              "prompt_hashes": {key: hashlib.sha256(value.encode()).hexdigest()
                                for key, value in prompts.items()}, "results": []}
    original_section = daily_note.section
    for condition in CONDITIONS:
        checker.without_date = condition == "A"
        def section(file, heading):
            return prompts[condition] if file == "checker.md" else original_section(file, heading)

        for case in CASES:
            meta = case_meta[case]
            payload = inputs[meta["note_date"]]
            child = next(child for child in payload["children"]
                         if child["child_id"] == child_ids[meta["child_key"]])
            for slot, draft in enumerate(drafts[case], 1):
                if checker.calls >= MAX_CALLS:
                    raise RuntimeError("OpenAI 호출 상한에 도달")
                with patch.object(daily_note, "section", section):
                    found = daily_note.review(checker, payload, child, draft["lines"])
                report["results"].append({"condition": condition, "case": case, "slot": slot,
                                          "source": draft["source"], "draft": draft["lines"],
                                          "kinds": [check["kind"] for check in found],
                                          "checks": [{key: check.get(key) for key in ("kind", "problem", "action")}
                                                     for check in found]})
                report["calls"] = checker.calls
                report["input_tokens"] = checker.input_tokens
                report["output_tokens"] = checker.output_tokens
                OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"{checker.calls}/{planned} {condition} {case} {slot}", flush=True)

    report["summary"] = [{"condition": condition, "case": case,
                          "sensitive": sum("sensitive" in row["kinds"] for row in report["results"]
                                           if row["condition"] == condition and row["case"] == case),
                          "date_check": sum("date_check" in row["kinds"] for row in report["results"]
                                            if row["condition"] == condition and row["case"] == case)}
                         for condition in CONDITIONS for case in CASES]
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"calls": checker.calls, "input_tokens": checker.input_tokens,
                      "output_tokens": checker.output_tokens}, ensure_ascii=False))


if __name__ == "__main__":
    main()
