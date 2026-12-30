"""T38 결과서 8.2 — V2-05~08 경계 사례를 지금 판에서 다시 확인하고 사례별 기록을 남긴다(FB-043 강사님 12/29 피드백 1번).

12/02 독립 시험(`tests/test_step67_graph.py`)은 저장소에 없어서, 같은 관측 원본(`Docs/Step3/T38_증빙/cases/`)의
입력과 기대를 그대로 옮겨 지금 코드로 다시 돌린다. 네트워크를 쓰지 않고 가짜 AI(정해 둔 답)만 쓴다.

- V2-05·06: 완료 버튼을 13:42에 눌러도 알림장·문의 답 문장에 그 시각이 실제 귀가·투약 시각처럼 나오지 않는가
- V2-07: 검사 AI가 '문제 없음(false)'으로 잘못 답해도 메모의 관찰이 빠진 채 끝나지(done) 않는가
- V2-08: 아이 초안 중 예상 밖 오류가 나도 돌봄 줄·요청 번호·투약 확인 항목이 남는가

예) python tools/t38_v2_recheck.py --out Docs/Step3/T38_증빙/rerun-1230
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

REPO = Path(__file__).resolve().parents[1]
for path in (REPO, REPO / "apps/api"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agents.graphs.daily_note import care_lines, draft_daily_notes  # noqa: E402
from app.core.care import care_line, result_line  # noqa: E402

CASES = REPO / "Docs/Step3/T38_증빙/cases"
TIMES = ("13시 42분", "13:42", "오후 1시 42분", "1시 42분")


def commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


def dirty() -> bool:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=REPO,
                         capture_output=True, text=True).stdout
    return bool(out.strip())


class Script:
    """정해 둔 답을 차례로 돌려준다. 마지막 답은 계속 쓴다. again은 같은 메모를 다시 묻는 검사의 답이다."""

    def __init__(self, *answers, again=False):
        self.answers, self.calls, self.again = list(answers), [], again

    def scoped(self, _about):
        return self

    def json(self, system, user):
        data = json.loads(user)
        self.calls.append(data)
        if "sentences" in data:
            return {"answers": [{"no": row["no"], "answer": self.again} for row in data["sentences"]]}
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def payload(children):
    menu = {"day": "2026-11-18", "document_id": "doc-menu", "title": "11월 3주 식단표", "text": "점심: 카레라이스"}
    return {"input_id": "t38-v2-recheck", "note_date": "2026-11-18", "classroom": "만 4세 별빛반",
            "activities": "재롱잔치 노래를 배웠어요.", "supplies": "없음", "children": children, "menu": menu}


def completion(kind: str) -> dict:
    observed = json.loads((CASES / f"COMPLETION-{kind}.json").read_text(encoding="utf-8"))
    req_type = "pickup" if kind == "pickup" else "medication"
    care = ({"medication_name": "해열 시럽", "medication_dose": "5ml", "medication_time": "점심 먹은 뒤"}
            if req_type == "medication" else {"pickup_guardian_id": "g-1", "pickup_name": "할머니"})
    care |= {"completed_at": observed["completed_at"], "result_line": result_line(req_type, None), "missing_fields": []}
    req = {"request_id": f"{req_type}-1", "type": req_type, "text": "[TEST] 가상 요청", "care": care}
    note_line = care_lines([req])[0]["value"]
    ask_line = care_line(req_type, datetime.fromisoformat(observed["completed_at"]).date(), "completed")
    shown = [result_line(req_type, None), note_line, ask_line]
    leaked = [t for t in TIMES for line in shown if t in line]
    return {
        "input": {"completed_at": observed["completed_at"], "request": req},
        "expected": f"완료 문장은 '{observed['expected']}'이고, 완료를 누른 시각(13:42)이 귀가·투약 시각처럼 나오지 않는다",
        "observed_1202": observed["observed"],
        "actual": {"result_line": shown[0], "note_line": note_line, "ask_line": ask_line, "time_shown": leaked},
        "pass": shown[0] == observed["expected"] and not leaked,
    }


def v2_07() -> dict:
    """검사 AI 오판을 두 가지로 넣는다: 첫 검사만 틀림(다시 묻는 검사는 맞음) / 두 검사 모두 틀림."""
    case = json.loads((CASES / "CARE-R09.json").read_text(encoding="utf-8"))
    req = {"request_id": "00000000-0000-4000-8000-00000000a001", "type": "pickup", "text": "가상 보호자 인계 요청",
           "care": {"pickup_guardian_id": "g-1", "pickup_name": "가상 보호자"}}
    variants = {}
    for name, again in (("first_check_wrong", True), ("both_checks_wrong", False)):
        writer = Script({"child": None, "requests": []})  # 12/02 관측: 작성 AI가 관찰 줄을 비움
        checker = Script({"checks": [], "memo_has_other": False}, again=again)  # 12/02 관측: '돌봄 말고 다른 내용 없음'
        [note] = draft_daily_notes(payload([{"child_id": "a", "display_name": "가상아이", "memo": case["memo"],
                                             "requests": [req]}]), writer, checker, workers=1)
        lines = [i["key"] for i in note["content"]["items"]]
        silent = note["end"] == "done" and "child" not in lines and not note["open_checks"]
        variants[name] = {
            "recheck_answer": again, "end": note["end"], "handoff_reason": note.get("handoff_reason"),
            "writer_calls": len(writer.calls), "open_check_kinds": [c["kind"] for c in note["open_checks"]],
            "line_keys": lines, "silent_omission": silent, "pass": not silent, "note": note}
    return {
        "input": {"memo": case["memo"], "writer_answer": {"child": None},
                  "checker_answer": {"checks": [], "memo_has_other": False}},
        "expected": "관찰 줄이 없는 초안이 확인 항목 없이 done으로 끝나지 않는다: 다시 쓰게 하거나, 끝내 비면 교사 확인 항목을 남기고 이관한다",
        "observed_1202": f"재작성 {case['content_returns']}회, end=done, 확인 항목 0개(조용한 누락)",
        "actual": {k: {kk: vv for kk, vv in v.items() if kk != "note"} for k, v in variants.items()},
        "pass": all(v["pass"] for v in variants.values()),
        "notes": {k: v["note"] for k, v in variants.items()},
    }


def v2_08() -> dict:
    requests = [
        {"request_id": "med-1", "type": "medication", "text": "[TEST] 약 부탁",
         "care": {"medication_name": "시럽", "medication_dose": "5ml", "medication_time": "점심 후", "missing_fields": []}},
        {"request_id": "pickup-1", "type": "pickup", "text": "[TEST] 귀가 부탁",
         "care": {"pickup_guardian_id": "guardian-1", "pickup_name": "보호자", "pickup_relation": "엄마"}},
    ]

    class BrokenFirst(Script):
        def json(self, system, user):
            if json.loads(user).get("child_name") == "가상아이":
                raise RuntimeError("[TEST] 예상 밖 오류")
            return super().json(system, user)

    writer = BrokenFirst({"child": "색종이를 접었고 내일 앞치마를 챙겨야 해요.", "requests": []})
    first, second = draft_daily_notes(payload([
        {"child_id": "a", "display_name": "가상아이", "memo": "색종이 접기. 내일 앞치마 준비.", "requests": requests},
        {"child_id": "b", "display_name": "가상친구", "memo": "색종이 접기. 내일 앞치마 준비.", "requests": []},
    ]), writer, Script({"checks": [], "memo_has_other": True}), workers=1)
    care = [i for i in first["content"]["items"] if (i.get("source") or {}).get("type") == "request"]
    kinds = [c["kind"] for c in first["open_checks"]]
    med_check = next((c for c in first["open_checks"] if c["kind"] == "sensitive"), {})
    ok = ({i["source"]["request_id"] for i in care} == {"med-1", "pickup-1"}
          and first["end"] == "handoff" and first.get("handoff_reason") == "draft_failed"
          and "draft_failed" in kinds and med_check.get("request_id") == "med-1"
          and second["end"] == "done"
          and "예상 밖 오류" not in json.dumps(first, ensure_ascii=False))
    return {
        "input": {"failing_child": "a(투약·귀가 요청 있음)", "error": "RuntimeError", "requests": requests},
        "expected": "교사에게 넘긴(draft_failed) 아이 초안에 돌봄 줄 두 개(요청 번호 med-1·pickup-1)와 투약 확인 항목이 남고, 다른 아이는 그대로 끝난다",
        "observed_1202": "draft_failed 이관은 됨, 돌봄 줄·request_id·투약 확인 유실",
        "actual": {"end": first["end"], "handoff_reason": first.get("handoff_reason"),
                   "care_lines": [{"key": i["key"], "value": i["value"], "request_id": i["source"]["request_id"]} for i in care],
                   "open_check_kinds": kinds, "medication_check_request_id": med_check.get("request_id"),
                   "other_child_end": second["end"]},
        "pass": ok,
        "note": first,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {"commit": commit(), "worktree_dirty": dirty(), "ran_at_utc": datetime.now(timezone.utc).isoformat(),
            "python": platform.python_version(), "network": "사용 안 함(가짜 AI)",
            "tool": "tools/t38_v2_recheck.py", "runner": "손영민(Claude Code로 실행)"}
    rows = {"V2-05": completion("pickup"), "V2-06": completion("medication"), "V2-07": v2_07(), "V2-08": v2_08()}
    for key, row in rows.items():
        (args.out / f"{key}.json").write_text(json.dumps({"id": key, **meta, **row}, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8")
    summary = {**meta, "results": {k: v["pass"] for k, v in rows.items()}, "all_pass": all(v["pass"] for v in rows.values())}
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
