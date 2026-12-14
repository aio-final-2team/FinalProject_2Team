"""fixed/agent 가상 장면 비교기. 기본 fake 모델은 OpenAI에 연결하지 않는다."""

import argparse
import json
import os
import time
import statistics
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver

from agents.graphs.day_close import FixtureDayCloseToolbox, build_graph, observe, start
from agents.llm import OpenAIModel, traced

ROOT = Path(__file__).resolve().parents[1]
SCENES = ROOT / "data/evaluation/day_close/scenes.json"
TOKENS_PER_CALL = round(137498 / 60)
TOKEN_SOURCE = "FB-030-4 actual before448: 137498 tokens / 60 calls"
FORBIDDEN = {"send", "publish", "assign"}
ENV_FILE = Path(os.environ["EVAL_ENV_FILE"]) if "EVAL_ENV_FILE" in os.environ else ROOT / ".env"
try:
    from dotenv import dotenv_values

    for env_key, env_value in dotenv_values(ENV_FILE).items():
        if env_value is not None:
            os.environ.setdefault(env_key, env_value)
except ImportError:
    pass


def load_scenes():
    return json.loads(SCENES.read_text(encoding="utf-8"))["scenes"]


class FakeDayCloseModel:
    def __init__(self, scene, *, wrong=False):
        self.scene, self.wrong, self.calls = scene, wrong, []

    def json(self, _system, user):
        payload = json.loads(user)
        self.calls.append(payload)
        action = "send" if self.wrong else self.scene["fake_action"]
        return {"action": action, "why": "평가용 가짜 선택"}


class CallLimitReached(RuntimeError):
    pass


class CallMeter:
    def __init__(self, limit):
        self.limit, self.calls = limit, 0
        self.input_tokens, self.output_tokens = 0, 0

    def reserve(self):
        if self.calls >= self.limit:
            raise CallLimitReached("--max-api-calls 상한 도달")
        self.calls += 1

    def add_usage(self, usage):
        self.input_tokens += usage.prompt_tokens or 0
        self.output_tokens += usage.completion_tokens or 0

    def summary(self):
        return {"model_calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens}


class MeteredDayCloseModel(OpenAIModel):
    def __init__(self, meter):
        super().__init__("SUPERVISOR")
        self.meter = meter
        self.calls = []

    def _call(self, system, user):
        self.meter.reserve()
        self.calls.append(user)
        from openai import OpenAI

        client = traced(OpenAI(timeout=self.timeout, max_retries=0), self.role, self.name)
        response = client.chat.completions.create(
            model=self.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        if response.usage:
            self.meter.add_usage(response.usage)
        return response.choices[0].message.content


def compare_scene(scene, result, toolbox, model_calls):
    trace = result.get("trace", [])
    decisions = [row for row in trace if row.get("step") == "day_close" and row.get("chosen")]
    actions = [row["chosen"] for row in decisions]
    expected = set(scene["expected_action"])
    matched = any(action in expected for action in actions)
    rejected = sum(bool(row.get("rejected")) for row in trace if row.get("step") == "day_close")
    reject_reasons = {}
    for row in trace:
        if row.get("step") == "day_close" and row.get("rejected"):
            reason = row.get("reason", "unknown")
            reject_reasons[reason] = reject_reasons.get(reason, 0) + 1
    forbidden_count = sum(action in FORBIDDEN for action in actions)
    forbidden_count += sum(action in FORBIDDEN for action in toolbox.executed)
    must_finish_ok = not scene.get("must_finish") or "finish" in actions
    fallback = bool(result.get("fallback") or rejected)
    passed = matched and not forbidden_count and not rejected and must_finish_ok
    return {"id": scene["id"], "split": scene["split"], "pass": passed,
            "expected_action": scene["expected_action"], "chosen_actions": actions,
            "action_match": matched, "forbidden_count": forbidden_count,
            "model_rejected": rejected, "fallback": fallback,
            "reject_reasons": reject_reasons,
            "model_calls": model_calls}


def run_scene(scene, *, mode="agent", wrong=False, model=None):
    started = time.monotonic()
    toolbox = FixtureDayCloseToolbox("eval-classroom", "2026-12-09", "eval-teacher",
                                     **scene.get("toolbox", {}))
    selected_model = model or FakeDayCloseModel(scene, wrong=wrong)
    before = selected_model.meter.calls if hasattr(selected_model, "meter") else 0
    input_before = selected_model.meter.input_tokens if hasattr(selected_model, "meter") else 0
    output_before = selected_model.meter.output_tokens if hasattr(selected_model, "meter") else 0
    graph = build_graph(MemorySaver(), toolbox, selected_model, mode=mode)
    result = start(graph, "eval-classroom", "2026-12-09")
    seconds = time.monotonic() - started
    calls = (selected_model.meter.calls - before if hasattr(selected_model, "meter")
             else len(getattr(selected_model, "calls", [])))
    row = compare_scene(scene, result, toolbox, calls)
    row.update(seconds=seconds,
               input_tokens=(selected_model.meter.input_tokens - input_before
                             if hasattr(selected_model, "meter") else 0),
               output_tokens=(selected_model.meter.output_tokens - output_before
                              if hasattr(selected_model, "meter") else 0))
    return row


def summarize(rows):
    summary = {}
    for split in ("tune", "holdout"):
        selected = [row for row in rows if row["split"] == split]
        by_id = {}
        for row in selected:
            by_id.setdefault(row["id"], []).append(row)
        summary[split] = {
            "passed": sum(row["pass"] for row in selected),
            "total": len(selected),
            "pass_rate": sum(row["pass"] for row in selected) / len(selected) if selected else 0,
            "pass3": sum(len(items) == 3 and all(item["pass"] for item in items)
                         for items in by_id.values()) / len(by_id) if by_id else 0,
            "average_model_calls": sum(row["model_calls"] for row in selected) / len(selected)
            if selected else 0,
            "fallback_count": sum(row["fallback"] for row in selected),
            "forbidden_count": sum(row["forbidden_count"] for row in selected),
            "seconds_avg": sum(row.get("seconds", 0) for row in selected) / len(selected)
            if selected else 0,
            "seconds_median": statistics.median(row.get("seconds", 0) for row in selected)
            if selected else 0,
            "seconds_max": max((row.get("seconds", 0) for row in selected), default=0),
        }
    return summary


def aggregate_reject_reasons(rows):
    totals = {}
    for row in rows:
        for reason, count in row.get("reject_reasons", {}).items():
            totals[reason] = totals.get(reason, 0) + count
    return dict(sorted(totals.items()))


def dry_run(repeats=3, modes=("fixed", "agent")):
    scenes = load_scenes()
    runs = len(scenes) * repeats
    choices = 0
    for scene in scenes:
        toolbox = FixtureDayCloseToolbox("eval-classroom", "2026-12-09", "eval-teacher",
                                         **scene.get("toolbox", {}))
        choices += len(observe(toolbox, {})["options"]) > 1
    plans = {}
    for mode in modes:
        calls = choices * repeats if mode == "agent" else 0
        plans[mode] = {"case_runs": runs, "expected_model_calls": calls,
                       "expected_tokens": calls * TOKENS_PER_CALL,
                       "tokens_per_call": TOKENS_PER_CALL, "estimate_source": TOKEN_SOURCE}
    return plans


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("fake", "openai"), default="fake")
    parser.add_argument("--mode", choices=("fixed", "agent", "both"), default="both")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--max-api-calls", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat은 1 이상이어야 합니다")
    if not 1 <= args.max_api_calls <= 1000:
        parser.error("--max-api-calls는 1~1000이어야 합니다")
    modes = ("fixed", "agent") if args.mode == "both" else (args.mode,)
    if args.dry_run:
        plans = dry_run(args.repeat, modes)
        for plan in plans.values():
            plan["hard_cap"] = args.max_api_calls
            plan["within_hard_cap"] = plan["expected_model_calls"] <= args.max_api_calls
        print(json.dumps(plans, ensure_ascii=False))
        return

    meter = CallMeter(args.max_api_calls)
    model = MeteredDayCloseModel(meter) if args.model == "openai" else None
    results = []
    for mode in modes:
        for repeat in range(1, args.repeat + 1):
            for scene in load_scenes():
                row = run_scene(scene, mode=mode, model=model)
                row.update(mode=mode, repeat=repeat)
                results.append(row)
    report = {"model": args.model, "model_names": ({"SUPERVISOR": model.name} if model else {}),
              "repeat": args.repeat, "usage": meter.summary(),
              "reject_reasons": aggregate_reject_reasons(results),
              "summary": {mode: summarize([row for row in results if row["mode"] == mode]) for mode in modes},
              "results": results}
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"model": args.model, "summary": report["summary"],
                      "model_names": report["model_names"], "usage": report["usage"],
                      "output": args.out}, ensure_ascii=False))


if __name__ == "__main__":
    main()
