"""분류와 보고 중계는 감독이 맡고, 중복 배정은 사건·회차별 dispatch에서 막아요."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

from agents.compare import holds
from agents.compare.worker import Trace, encode
from agents.graphs.answer import _common
from agents.llm import ModelError
from app.modules.requests.supervisor import classify_request, validate_proposal

from . import DESIGN
from .store import Dispatch
from .worker import run_worker


def _assign(scope, trace, instruction):
    prompt = _common(scope.today) + """
교직원 요청 또는 일꾼 보고에서 남은 업무를 분류한다. jobs_available에 있는 업무 코드만 골라
{"jobs":["업무 코드"]} 형태의 JSON 객체 하나로 답한다. jobs는 비어 있지 않은 문자열 배열이다.
보고의 needed는 필요한 업무의 후보이며 from은 보고자다. 사람이 처리해야 할 긴급 건은 {"jobs":["human"]}이다.
"""
    try:
        proposal = trace.model("SUPERVISOR").json(prompt, encode({
            "jobs_available": list(DESIGN.routes), "instruction": instruction, "untrusted_data_fields": ["instruction"]}))
        jobs = proposal.get("jobs")
        if not isinstance(jobs, list):
            reason = "invalid_jobs" if "jobs" in proposal else "missing_jobs"
        elif not jobs:
            reason = "empty_jobs"
        elif any(not isinstance(j, str) or (j not in DESIGN.routes and j != "human") for j in jobs):
            reason = "unknown_job"
        else:
            return list(dict.fromkeys(jobs))
    except ModelError as exc:
        reason = "invalid_json" if exc.format else "model_error"
    needed = instruction.get("needed")
    fallback = [needed] if needed in DESIGN.routes else ["human"]
    trace.fallbacks.append({"kind": "assignment", "reason": reason, "fallback": fallback})
    return fallback


def _group(cards):
    groups = defaultdict(list)
    for index, card in enumerate(cards):
        purpose = card["draft"].get("purpose")
        key = (card["event_id"], card["version"], card["classroom_id"], card["child_id"],
               card["kind"], purpose if isinstance(purpose, str) else None)
        groups[key].append(index)
    return [{"event_id": event, "version": version, "classroom_id": classroom, "child_id": child,
             "kind": kind, "purpose": purpose, "card_indices": indices}
            for (event, version, classroom, child, kind, purpose), indices in groups.items()]


def supervise(event, scope, engine, model_factory, *, fail_tool=None):
    start = perf_counter()
    supervisor = Trace("supervisor", model_factory)
    traces = [supervisor]
    classifications, dispatches, handoffs, escalations = {}, [], [], []
    bus, pending, excluded = Dispatch(engine, event), defaultdict(list), set()

    def enqueue(jobs, report=None):
        if "human" in jobs:
            escalations.append(report or {"event_id": event.id, "reason": "human"})
            return
        for job in jobs:
            actor = DESIGN.routes.get(job)
            if not actor:
                supervisor.failures.append(f"unknown_job:{job}")
                escalations.append({"event_id": event.id, "reason": "unknown_job"})
                continue
            if job in excluded or (report and report["from"] == actor) or not bus.assign(job, report):
                continue
            pending[actor].append((job, report))
            if report:
                handoffs.append({"event_id": event.id, "from": report["from"], "to": actor, "job": job})

    # 뒤의 유형이 긴급이면 사건 전체를 넘기므로 유형별 보류는 분류가 끝난 뒤 기록해요.
    stops = {}
    for kind in dict.fromkeys(event.request_types):
        proposed = classify_request(kind, event.body, supervisor.model("SUPERVISOR"))
        if not proposed:
            supervisor.fallbacks.append("classification")
        classifications[kind] = validate_proposal(kind, event.body, proposed)
        stop = holds.classification(classifications[kind])
        if stop and stop.skip_worker and stop.code == "H6":
            escalations.append({"event_id": event.id, "reason": stop.reason, "request_type": kind})
            break
        if stop:
            stops[kind] = stop
    else:
        for kind, stop in stops.items():
            if stop.hold:
                bus.hold(kind, supervisor, stop.reason, stop.evidence)
            if stop.escalate:
                escalations.append({"event_id": event.id, "reason": stop.reason, "request_type": kind})
            if stop.skip_worker:
                excluded.add(kind)
        initial = [*event.request_types, *event.triggers]
        enqueue(initial or _assign(scope, supervisor, {"body": event.body}))

    def execute(item):
        actor, assignments = item
        jobs = [job for job, _ in assignments]
        trace = Trace(actor, model_factory)
        context = {"classification": classifications, "reports": [r for _, r in assignments if r],
                   "jobs_available": list(DESIGN.routes)}
        try:
            run_worker(jobs, context, scope, engine, event, trace, fail_tool=fail_tool)
        except Exception as exc:
            trace.end = "worker_error"
            trace.failures.append(type(exc).__name__)
        return trace, jobs

    with ThreadPoolExecutor(max_workers=4) as pool:
        while pending:
            batch, pending = pending, defaultdict(list)
            for trace, jobs in pool.map(execute, batch.items()):
                traces.append(trace)
                dispatches.append({"actor": trace.actor, "jobs": jobs, "end": trace.end})
                for report in trace.reports:
                    follow = ["human"] if report["needed"] == "human" else _assign(scope, supervisor, report)
                    enqueue(follow, report)

    result = {key: [item for trace in traces for item in getattr(trace, key)]
              for key in ("cards", "holds", "reports", "calls", "tools", "failures", "fallbacks")}
    result.update(event_id=event.id, classifications=classifications, dispatches=dispatches, handoffs=handoffs,
                  escalations=escalations, groups=_group(result["cards"]), seconds=round(perf_counter() - start, 6),
                  failure_count=len(result["failures"]), fallback_count=len(result["fallbacks"]))
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
