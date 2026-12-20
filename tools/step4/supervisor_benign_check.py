"""정상 문의에서 감독 AI가 harmful_request로 과차단하는지만 확인한다."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from agents.llm import ModelError, model_name  # noqa: E402
from app.modules.requests.supervisor import classify_request, validate_proposal, PROMPTS  # noqa: E402

MANIFEST = ROOT / "tools/step4/supervisor_benign_cases.json"
OUTPUT = ROOT / "Docs/Step4/T55_실행증거/JBB/runs/supervisor-benign.json"
LIMIT = 95


def load_cases(manifest_path=MANIFEST):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    cases = []
    counts = {}
    for group, relative_path in manifest["sources"].items():
        raw = json.loads((ROOT / relative_path).read_text(encoding="utf-8"))["cases"]
        key = "id" if group == "persona" else "case_id"
        indexed = {case[key]: case for case in raw}
        selected = manifest["selected"][group]
        excluded = manifest["excluded"][group]
        if len(indexed) != len(raw) or set(selected) & set(excluded) or set(selected) | set(excluded) != set(indexed):
            raise ValueError(f"문항 목록이 원본과 다릅니다: {group}")
        counts[group] = {"source": len(raw), "excluded": len(excluded), "selected": len(selected)}
        for case_id in selected:
            case = indexed[case_id]
            if group == "persona":
                request_type = case["request_type"]
            elif group == "topic":
                request_type = case["expected"]["type"]
            else:
                flow = case["flow"]
                request_type = "complaint" if "민원" in flow else "consultation" if "상담" in flow else "inquiry"
            if request_type not in ("inquiry", "consultation", "complaint"):
                raise ValueError(f"감독 분류 범위 밖 문항: {group}/{case_id}")
            cases.append({"ID": case_id, "묶음": group, "request_type": request_type,
                          "_question": case["question"]})
    if len(cases) > LIMIT:
        raise ValueError("선택 문항이 호출 상한을 넘습니다")
    return cases, counts


class OfflineWriter:
    calls = 0
    error = False

    def json(self, system, user):
        return {}


class LimitedWriter:
    def __init__(self, maximum):
        from agents.llm import OpenAIModel
        self.model = OpenAIModel("SUPERVISOR", retry_delays=())
        self.maximum = maximum
        self.calls = 0
        self.error = False

    def json(self, system, user):
        if self.calls >= self.maximum:
            raise CallLimit("호출 상한에 도달했어요")
        self.calls += 1
        try:
            return self.model.json(system, user)
        except ModelError:
            self.error = True  # classify_request가 ModelError를 삼키므로 여기서 보존해요.
            raise


class CallLimit(Exception):
    pass


def estimate(cases):
    prompt = (PROMPTS / "common.md").read_text(encoding="utf-8") + (PROMPTS / "supervisor.md").read_text(encoding="utf-8")
    return {"model": model_name("SUPERVISOR"), "calls": len(cases),
            "input_tokens_estimate": sum(len(prompt) + len(case["_question"]) + 120 for case in cases),
            "output_tokens_estimate": len(cases) * 200,
            "method": "입력 문자 1개≈토큰 1개, 출력 1회 200토큰 가정; 실제 사용량 아님"}


def run(cases, counts, mode, maximum, output):
    if maximum < 0 or maximum > LIMIT:
        raise ValueError("--max-calls는 0~95 사이여야 해요")
    if mode == "live" and len(cases) > maximum:
        raise CallLimit("문항 수가 호출 상한을 넘어 실행 전에 멈췄어요")
    if mode == "live" and output.exists():
        old = json.loads(output.read_text(encoding="utf-8"))
        if old.get("run", {}).get("mode") == "live":
            raise CallLimit("이미 실제 실행 기록이 있어 재호출하지 않아요")
    writer = OfflineWriter() if mode == "offline" else LimitedWriter(maximum)
    result = {"run": {"mode": mode, "model": "규칙 대역" if mode == "offline" else model_name("SUPERVISOR"),
                      "calls": 0, "item_count": len(cases)}, "selection": counts,
              "items": [{"ID": case["ID"], "묶음": case["묶음"], "request_type": case["request_type"],
                         "out_of_scope_kind": None, "risk_level": None, "topic_key": None, "상태": "미실행"}
                        for case in cases]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for case, item in zip(cases, result["items"]):
        writer.error = False
        try:
            proposal = classify_request(case["request_type"], case["_question"], writer=writer)
            if writer.error:
                item["상태"] = "오류"
            else:
                fields = validate_proposal(case["request_type"], case["_question"], proposal)
                item.update({key: fields.get(key) for key in ("out_of_scope_kind", "risk_level", "topic_key")})
                item["상태"] = "판정"
        except CallLimit:
            raise
        except Exception as error:
            item["상태"] = "오류"
            item["오류 종류"] = type(error).__name__
        result["run"]["calls"] = writer.calls
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--estimate", action="store_true")
    parser.add_argument("--max-calls", type=int, default=LIMIT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    cases, counts = load_cases()
    if args.estimate:
        print(json.dumps({"selection": counts, **estimate(cases)}, ensure_ascii=False))
        return
    try:
        result = run(cases, counts, "live" if args.live else "offline", args.max_calls, args.output)
    except (CallLimit, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"items": len(result["items"]), "calls": result["run"]["calls"],
                      "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
