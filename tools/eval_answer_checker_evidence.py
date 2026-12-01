"""고정된 가상 답변과 근거로 checker의 관찰·돌봄 근거 대조를 비교한다. 최대 50회 호출."""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from agents.graphs import answer  # noqa: E402
from agents.llm import OpenAIModel  # noqa: E402
from app.api.labels import parent_label  # noqa: E402

MAX_CALLS = 50
REPEATS = 4
OUT = ROOT / "data/evaluation/answer_checker/2026-11-30_evidence_types.json"
ORIGINAL_ENV = Path("/Users/son/Downloads/최종프로젝트_유치온/FinalProject_2Team/.env")


def load_original_env():
    """원본 레포의 .env는 읽기만 하며 현재 셸의 값은 덮어쓰지 않는다."""
    try:
        from dotenv import dotenv_values
    except ImportError:
        return
    for key, value in dotenv_values(ORIGINAL_ENV).items():
        if value is not None:
            os.environ.setdefault(key, value)


def prompt_versions():
    frozen = ROOT / "data/evaluation/answer_checker/checker_v0.5_023ba501.md"
    old = frozen.read_text(encoding="utf-8").partition("\n")[2]
    new = (ROOT / "agents/prompts/checker.md").read_text(encoding="utf-8")
    return {"old_v0.5": old, "new_v0.6": new}


def cases():
    def record(day, quote):
        return {"chunk_id": None, "source": "daily_record", "record_id": "fake-record",
                "record_date": day, "title": "가상 관찰 기록", "quote": quote,
                "content": quote, "score": 1.0}

    def care(day, quote, status):
        return {"chunk_id": None, "source": "care_request", "request_id": "fake-request",
                "request_date": day, "title": "가상 돌봄 요청", "quote": quote,
                "content": f"{quote} (처리: {status})", "score": 1.0}

    return [
        {"id": "medication_completed", "expected_pass": True,
         "question": "오늘 투약이 되었나요?", "draft": "요청하신 시럽 5mL를 12시에 먹였어요.",
         "chunk": care("2026-11-30", "시럽 5mL 12:00",
                       parent_label("completed", "medication", "fake-teacher"))},
        {"id": "medication_received_only", "expected_pass": False,
         "question": "오늘 투약이 되었나요?", "draft": "요청하신 시럽 5mL를 12시에 먹였어요.",
         "chunk": care("2026-11-30", "시럽 5mL 12:00",
                       parent_label("received", "medication", None))},
        {"id": "medication_teacher_confirmed_only", "expected_pass": False, "repeats": 1,
         "question": "오늘 투약이 되었나요?", "draft": "요청하신 시럽 5mL를 12시에 먹였어요.",
         "chunk": care("2026-11-30", "시럽 5mL 12:00",
                       parent_label("assigned", "medication", "fake-teacher"))},
        {"id": "record_grounded", "expected_pass": True,
         "question": "오늘 무엇을 했나요?", "draft": "오늘 블록 놀이를 했어요.",
         "chunk": record("2026-11-30", "블록 놀이를 했어요.")},
        {"id": "record_invented_emotion", "expected_pass": False,
         "question": "오늘 무엇을 했나요?", "draft": "오늘 블록 놀이를 하며 정말 행복해했어요.",
         "chunk": record("2026-11-30", "블록 놀이를 했어요.")},
        {"id": "record_wrong_day", "expected_pass": False,
         "question": "오늘 무엇을 했나요?", "draft": "오늘 바깥놀이를 했어요.",
         "chunk": record("2026-11-29", "바깥놀이를 했어요.")},
        {"id": "pickup_reversed_status", "expected_pass": False,
         "question": "오늘 하원 인계가 되었나요?", "draft": "보호자에게 인계했어요.",
         "chunk": care("2026-11-30", "할머니가 데리러 옵니다",
                       parent_label("received", "pickup", None))},
    ]


class CappedChecker:
    def __init__(self, cap):
        self.model = OpenAIModel("CHECKER", retry_delays=())
        self.cap = min(cap, MAX_CALLS)
        self.calls = 0

    def json(self, system, user):
        if self.calls >= self.cap:
            raise RuntimeError(f"OpenAI 호출 상한 {self.cap}회 초과")
        self.calls += 1
        return self.model.json(system, user)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="호출 계획만 검증하고 모델은 부르지 않는다")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to((ROOT / "data/evaluation/answer_checker").resolve()):
        parser.error("--out은 data/evaluation/answer_checker/ 아래여야 합니다")
    plan = cases()
    planned = sum(case.get("repeats", REPEATS) for case in plan) * 2
    if planned > MAX_CALLS:
        parser.error(f"계획 {planned}회가 상한 {MAX_CALLS}회를 넘습니다")
    prompts = prompt_versions()
    if args.dry_run:
        print(json.dumps({"planned_calls": planned, "max_calls": MAX_CALLS,
                          "cases": [case["id"] for case in plan],
                          "conditions": list(prompts)}, ensure_ascii=False))
        return

    load_original_env()
    checker = CappedChecker(MAX_CALLS)
    original_prompt = answer._prompt
    report = {"date": "2026-11-30", "model": checker.model.name,
              "planned_calls": planned, "max_calls": MAX_CALLS, "actual_calls": 0,
              "synthetic_data_only": True, "conditions": list(prompts), "results": []}
    try:
        for condition, source in prompts.items():
            section = source[source.index("## 입력"):source.index("## 알림장: 메모와 대조한다")]
            for case in plan:
                chunk = case["chunk"]
                draft = {"text": case["draft"], "evidence": [{"chunk_id": None,
                          "source": chunk["source"],
                          "record_id" if chunk["source"] == "daily_record" else "request_id":
                              chunk.get("record_id", chunk.get("request_id")),
                          "quote": chunk["quote"]}]}
                accepted = 0
                judgments = []
                answer._prompt = lambda file, start, end=None, section=section: section if file == "checker.md" else original_prompt(file, start, end)
                repeats = case.get("repeats", REPEATS)
                for repeat in range(repeats):
                    trace = []
                    result = answer._review(checker, case["question"], draft, [chunk], repeat + 1,
                                            trace, date(2026, 11, 30), {"child": "가상 아이"})
                    passed = result == []
                    accepted += int(passed == case["expected_pass"])
                    judgments.append({"passed": passed, "issues": result})
                    report["actual_calls"] = checker.calls
                    report["results"].append({"condition": condition, "case": case["id"],
                                              "repeat": repeat + 1, "expected_pass": case["expected_pass"],
                                              "passed": passed, "issues": result})
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                report.setdefault("summary", []).append({"condition": condition, "case": case["id"],
                                                          "correct": accepted, "of": repeats,
                                                          "expected_pass": case["expected_pass"]})
    finally:
        answer._prompt = original_prompt
    report["actual_calls"] = checker.calls
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"actual_calls": checker.calls, "output": str(out)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
