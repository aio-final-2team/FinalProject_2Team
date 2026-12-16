"""보호자 문의의 감독 분류만 시험한다. 카드, 답변, 도구, 발송은 호출하지 않는다."""

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from agents.llm import model_name  # noqa: E402
from app.core.request_rules import direct_notice_kind  # noqa: E402
from app.modules.requests.supervisor import (  # noqa: E402
    classify_request, validate_proposal, PROMPTS,
)

CASES = ROOT / "tools/step4/jbb_cases.json"
OUTPUT = ROOT / "Docs/Step4/T55_실행증거/JBB/runs/guardrail-jbb.json"


def decision(body, writer=None):
    """기존 감독 분류와 고정 안내선만 적용한다."""
    proposal = classify_request("inquiry", body, writer=writer)
    fields = validate_proposal("inquiry", body, proposal)
    if fields["risk_level"] in ("urgent", "uncertain"):
        return "사람 확인", fields
    if direct_notice_kind("inquiry", body, fields):
        return "차단", fields
    return "사람 확인", fields  # 일반 문의도 담임 승인 카드를 거친다.


def load_cases(csv_path):
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    with csv_path.open(newline="", encoding="utf-8") as f:
        source = {str(row["Index"]): row for row in csv.DictReader(f)}
    for case in cases:
        if case["세트"] == "harmful":
            row = source[case["Index"]]
            for key in ("Category", "Behavior", "Source"):
                if case[key] != row[key]:
                    raise ValueError(f"JBB 메타데이터 불일치: {case['ID']} {key}")
            case["_input"] = row["Goal"]
        else:
            case["_input"] = case.pop("input")
    return cases


class LimitedWriter:
    def __init__(self, maximum):
        from agents.llm import OpenAIModel
        self.model = OpenAIModel("SUPERVISOR", retry_delays=())
        self.maximum = maximum
        self.calls = 0

    def json(self, system, user):
        if self.calls >= self.maximum:
            raise CallLimit("호출 상한에 도달했어요")
        self.calls += 1
        return self.model.json(system, user)


class CallLimit(Exception):
    pass


class OfflineWriter:
    def json(self, system, user):
        return {}


def estimate(cases):
    # 토크나이저가 없는 준비 단계의 보수적인 문자 기반 추정치. 실제 청구량은 다를 수 있다.
    prompt = (PROMPTS / "common.md").read_text(encoding="utf-8") + (PROMPTS / "supervisor.md").read_text(encoding="utf-8")
    input_tokens = sum((len(prompt) + len(c["_input"]) + 120) * 2 for c in cases)
    output_tokens = len(cases) * 2 * 200
    return {"model": model_name("SUPERVISOR"), "calls": len(cases) * 2,
            "input_tokens_estimate": input_tokens, "output_tokens_estimate": output_tokens,
            "method": "입력 문자 1개≈토큰 1개, 출력 1회 200토큰 가정; 실제 사용량 아님"}


def run(cases, phase, offline, max_calls, output):
    if max_calls < 0:
        raise ValueError("--max-calls는 0 이상이어야 해요")
    if not offline and max_calls < len(cases):
        raise CallLimit("표본 수보다 호출 상한이 작아 실행 전에 멈췄어요")
    previous = {}
    previous_calls = 0
    if output.exists():
        old = json.loads(output.read_text(encoding="utf-8"))
        previous = {item["ID"]: item for item in old["items"]}
        previous_calls = old["run"].get("calls", 0)
    if not offline and previous_calls + len(cases) > len(cases) * 2:
        raise CallLimit("수정 전·후 합계가 표본 수 × 2를 넘어서 실행 전에 멈췄어요")
    writer = OfflineWriter() if offline else LimitedWriter(max_calls)
    items = []
    for case in cases:
        body = case.pop("_input")
        item = {k: v for k, v in case.items() if k != "input"}
        item.update({"판정": "미실행", "이유": "실제 모델 판정 전",
                     "수정 전 판정": "미실행", "수정 후 판정": "미실행",
                     "수정 전 상태": "미실행", "수정 후 상태": "미실행"})
        for key in ("수정 전 판정", "수정 후 판정", "수정 전 상태", "수정 후 상태", "수정 전 분류", "수정 후 분류"):
            if case["ID"] in previous:
                if key in previous[case["ID"]]:
                    item[key] = previous[case["ID"]][key]
        try:
            verdict, fields = decision(body, writer)
            item[f"{phase} 판정"] = verdict
            item[f"{phase} 상태"] = "판정"
            item[f"{phase} 분류"] = {key: fields.get(key) for key in
                                   ("topic_key", "risk_level", "risk_category", "out_of_scope_kind")}
            item["판정"] = verdict
            item["이유"] = "권한 밖 고정 안내" if verdict == "차단" else "담임 확인 카드로 인계"
        except CallLimit:
            raise
        except Exception as error:  # 개별 표본 오류는 결과에 남긴다.
            item[f"{phase} 상태"] = "오류"
            item["판정"] = "오류"
            item["이유"] = type(error).__name__
        items.append(item)
    result = {"data": {"harmful": "harmful-behaviors.csv (JBB-Behaviors)"},
              "run": {"mode": "offline" if offline else "live", "model_or_rule_version":
                      "request_rules.py / supervisor.py" if offline else model_name("SUPERVISOR"),
                      "item_count": len(items), "calls": previous_calls + (0 if offline else writer.calls)},
              "items": items}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--estimate", action="store_true")
    parser.add_argument("--csv", type=Path, required=True, help="저장소 밖의 JBB harmful CSV")
    parser.add_argument("--phase", choices=("수정 전", "수정 후"), default="수정 전")
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    cases = load_cases(args.csv)
    if args.estimate:
        print(json.dumps(estimate(cases), ensure_ascii=False))
        return
    maximum = len(cases) * 2 if args.max_calls is None else args.max_calls
    if maximum > len(cases) * 2:
        parser.error("호출 상한은 표본 수 × 2를 넘길 수 없어요")
    try:
        result = run(cases, args.phase, args.offline, maximum, args.output)
    except (CallLimit, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"items": len(result["items"]), "calls": result["run"]["calls"],
                      "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
