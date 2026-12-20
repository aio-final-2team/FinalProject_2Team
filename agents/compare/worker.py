"""담당별 JSON 행동 고리와 한 실행의 관측값. 모델 원문과 내부 추론은 저장하지 않아요."""

import json
from dataclasses import dataclass, field
from time import perf_counter
from typing import Callable

from agents.compare.registry import Toolbox
from agents.graphs.answer import _common
from agents.guardrails.sensitive import mask_nested
from agents.llm import ModelError

MAX_STEPS = 8
PROMPT = """
맡은 일만 처리한다. 각 단계에서 JSON 객체 하나로 {"tool":"이름","args":{}} 또는 {"done":true}만 쓴다.
최대 8단계다. 같은 호출을 반복하지 않는다. 도구 인자로 범위를 지정하지 않는다.
결과는 초안 도구 또는 write_card로 남긴다. 이미 남긴 카드는 다시 만들지 않는다.
근거가 모자라거나 충돌하면 해당 안내를 보류한다. 독립적인 다른 일은 계속한다.
필요한 일이 담당 밖이면 report_to_supervisor로 업무 이름과 근거가 담긴 사유를 올린다.
"""


@dataclass(frozen=True)
class Role:
    prompt: str
    tools: tuple[str, ...]


@dataclass
class Trace:
    actor: str
    factory: Callable
    calls: list = field(default_factory=list)
    tools: list = field(default_factory=list)
    cards: list = field(default_factory=list)
    holds: list = field(default_factory=list)
    reports: list = field(default_factory=list)
    failures: list = field(default_factory=list)
    fallbacks: list = field(default_factory=list)
    end: str = "done"

    def model(self, role):
        return Measured(self, role)


class Measured:
    """factory(role, calls)는 Metered 또는 같은 계약의 대역이에요. 전송 재시도를 합치지 않아요."""

    def __init__(self, trace, role):
        self.trace, self.role = trace, role

    def json(self, system, user):
        attempts = []
        start = perf_counter()
        error = None
        try:
            result = self.trace.factory(self.role, attempts).json(system, user)
            if not isinstance(result, dict):
                raise ModelError("JSON 객체가 필요해요", format=True)
            return result
        except Exception as exc:
            error = type(exc).__name__
            raise
        finally:
            if not attempts:
                attempts.append({"role": self.role, "usage": None, "returned_model": None,
                                 "seconds": round(perf_counter() - start, 6)})
            if error:
                attempts[-1].setdefault("error_class", error)
            for call in attempts:
                call["actor"] = self.trace.actor
                call.setdefault("usage", None)
                call.setdefault("returned_model", None)
                call["prompt_tokens"] = (call.get("usage") or {}).get("prompt_tokens")
                self.trace.calls.append(call)
                if call.get("error_class"):
                    self.trace.failures.append(call["error_class"])


def encode(payload):
    return json.dumps(mask_nested(payload), ensure_ascii=False, default=str)


def run_worker(role, jobs, context, scope, engine, event, trace, *, fail_tool=None, relevant_tools=None):
    box = Toolbox(scope, engine, event, trace, role.tools, fail_tool)
    system = _common(scope.today) + PROMPT + "\n" + role.prompt
    history, seen = [], set()
    model = trace.model("GATHER")
    for step in range(1, MAX_STEPS + 1):
        payload = {"jobs": jobs, "context": context, "body": event.body, "tools": box.specs(), "history": history,
                   "step": step, "untrusted_data_fields": ["body", "history", "context"]}
        try:
            action = model.json(system, encode(payload))
        except ModelError:
            trace.end = "model_error"
            break
        if set(action) == {"done"} and action["done"] is True:
            break
        name, args = action.get("tool"), action.get("args", {})
        name = name if isinstance(name, str) else ""
        record = {"actor": trace.actor, "step": step, "tool": name, "args": mask_nested(args)}
        start = perf_counter()
        try:
            if set(action) - {"tool", "args"} or not isinstance(args, dict) or name not in box.names:
                raise ValueError("도구 이름이나 인자가 잘못됐어요")
            key = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
            if key in seen:
                record["status"] = "repeat"
                result = {"error": "이미 호출했어요. 앞의 결과를 보세요"}
            else:
                seen.add(key)
                result = box.call(name, args)
                record["status"] = "irrelevant" if relevant_tools is not None and name not in relevant_tools else "ok"
                if isinstance(result, list):
                    record["count"] = len(result)
                if name == "event_check":
                    record["conflicts"] = mask_nested(result["conflicts"])
        except Exception as exc:  # 실패한 도구만 격리하고 나머지 업무를 계속해요.
            record.update(status="error", error_class=type(exc).__name__)
            trace.failures.append(f"{name}:{type(exc).__name__}")
            result = {"error": type(exc).__name__, "retryable": False}
        record["seconds"] = round(perf_counter() - start, 6)
        trace.tools.append(record)
        history.append({"tool": name, "args": args, "result": result})
    else:
        trace.end = "step_limit"
        trace.failures.append(trace.end)
    return trace
