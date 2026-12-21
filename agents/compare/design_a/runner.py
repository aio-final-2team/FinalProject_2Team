"""한 사건의 복원 DB와 설계 A 스키마를 모든 단계가 공유해요."""

from datetime import datetime
from time import perf_counter

from app.mock import seed

from . import events
from .ports import Event, Scope
from .supervisor import supervise


def _step(engine, fixtures, item, history, factory, fail_tool):
    at = datetime.fromisoformat(item["at"]) if "at" in item else fixtures.START
    args = dict(item.get("scope", {}))
    args.setdefault("org_id", str(seed.ORG))
    args.setdefault("classroom_id", str(seed.CLASS_STAR))
    args.setdefault("teacher_id", str(seed.TEACHER))
    if item.get("request_types") and not (args.get("child_id") and args.get("guardian_id")):
        raise ValueError("보호자와 아이 정보가 필요해요")
    if item.get("transcript"):
        if args.get("guardian_id") or not args.get("child_id"):
            raise ValueError("상담 녹취록은 담임 교사 전용이에요")
        args["transcript"] = fixtures.transcripts()[item["transcript"]]
    scope = Scope(now=fixtures.clock(at).now(fixtures.KST), fixtures=fixtures, **args)
    info = {"event_id": item["id"], "at": scope.now.isoformat(), "body": item["body"]}
    info.update(events.apply_action(engine, item.get("action"), scope, history))
    if "human" in info:
        return info
    event = Event(item["id"], item["body"], tuple(item.get("request_types", ())),
                  tuple(item.get("triggers", ())), item.get("version", 1))
    return info | supervise(event, scope, engine, factory, fail_tool=fail_tool)


def _totals(steps):
    totals = {name: sum(len(step.get(name, ())) for step in steps)
              for name in ("cards", "holds", "reports", "handoffs", "escalations", "calls", "tools", "failures", "fallbacks")}
    usages = [c["usage"] for s in steps for c in s.get("calls", []) if c["usage"]]
    totals["missing_usage"] = totals["calls"] - len(usages)
    totals["max_prompt_tokens"] = max((u["prompt_tokens"] for u in usages), default=None)
    for key in ("prompt_tokens", "completion_tokens", "cached_tokens", "total_tokens"):
        totals[key] = sum(u[key] for u in usages) if usages else None
    return totals


def run_case(case, *, fixtures, model_factory):
    steps, seconds = [], None
    try:
        with fixtures.restore() as engine:
            events.install(engine)
            start = perf_counter()
            for item in case["event"]:
                try:
                    step = _step(engine, fixtures, item, steps, model_factory, case.get("fail_tool"))
                except Exception as exc:
                    step = {"event_id": item["id"], "failures": [type(exc).__name__], "error": "event"}
                steps.append(step)
            seconds = round(perf_counter() - start, 6)
    except Exception as exc:
        steps.append({"error": "case", "failures": [type(exc).__name__]})
    return {"case_id": case["id"], "steps": steps, "seconds": seconds, "totals": _totals(steps)}
