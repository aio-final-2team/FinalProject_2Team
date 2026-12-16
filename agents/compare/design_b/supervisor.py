"""분류와 역할 간 배정을 맡고, 역할 안의 항목 처리는 작업대에 맡겨요."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import perf_counter

from agents.compare import holds
from agents.compare.worker import Trace, encode
from agents.graphs.answer import _common
from agents.llm import ModelError
from app.modules.requests.supervisor import classify_request, validate_proposal

from . import ledger
from .tools import Event, Scope
from .worker import run_worker


@dataclass(frozen=True, kw_only=True)
class ClassifiedEvent(Event):
    scope: Scope
    classifications: dict
    case_jobs: frozenset[str]
    blocked: set[str]


def _assign(routes, scope, trace, instruction):
    prompt = _common(scope.today) + """
교직원 요청 또는 일꾼 보고에서 남은 업무를 분류한다. jobs_available에 있는 업무 코드만 골라
{"jobs":["업무 코드"]} 형태의 JSON 객체 하나로 답한다. jobs는 비어 있지 않은 문자열 배열이다.
보고의 needed는 필요한 업무의 후보이며 from은 보고자다. 담당자 배정과 중복 제거는 코드가 처리한다.
사람이 처리해야 할 긴급 건은 {"jobs":["human"]}이다."""
    try:
        jobs = trace.model("SUPERVISOR").json(prompt, encode({
            "jobs_available": list(routes), "instruction": instruction, "untrusted_data_fields": ["instruction"]})).get("jobs")
        if isinstance(jobs, list) and jobs and all(isinstance(j, str) and (j in routes or j == "human") for j in jobs):
            return list(dict.fromkeys(jobs))
        reason = "invalid_jobs"
    except ModelError as exc:
        reason = "invalid_json" if exc.format else "model_error"
    needed = instruction.get("needed")
    fallback = [needed] if needed in routes else ["human"]
    trace.fallbacks.append(dict(kind="assignment", reason=reason, fallback=fallback))
    return fallback


def _group(cards):
    groups = {}
    for index, card in enumerate(cards):
        purpose = card["draft"].get("purpose")
        key = {k: card[k] for k in ("event_id", "version", "classroom_id", "child_id", "kind")}
        key["purpose"] = purpose if isinstance(purpose, str) else None
        groups.setdefault(tuple(key.values()), dict(key, card_indices=[]))["card_indices"].append(index)
    return list(groups.values())


def supervise(design, event, scope, engine, factory, fail_tool=None):
    start = perf_counter()
    supervisor = Trace("supervisor", factory)
    traces, dispatches, handoffs, escalations = [supervisor], [], [], []
    pending, blocked, classifications = defaultdict(list), set(), {}
    case_jobs = frozenset(job for job, actor in design.routes.items() if actor == "consult")
    event = ClassifiedEvent(**vars(event), scope=scope, classifications=classifications, case_jobs=case_jobs, blocked=blocked)

    def enqueue(jobs, report=None):
        if "human" in jobs:
            escalations.append(report or dict(event_id=event.id, reason="human"))
            return
        source, reason = (report["from"], report["reason"]) if report else (None, None)
        targets = set()
        for job in jobs:
            actor = design.routes.get(job)
            if not actor:
                supervisor.failures.append(f"unknown_job:{job}")
                escalations.append(dict(event_id=event.id, reason="unknown_job"))
            elif actor != source and job not in blocked and ledger.dispatch(engine, event, actor, job, source, reason):
                pending[actor].append((job, report))
                if source and actor not in targets:
                    handoffs.append({"event_id": event.id, "from": source, "to": actor, "job": job})
                    targets.add(actor)

    for job in dict.fromkeys(event.request_types):
        proposal = classify_request(job, event.body, supervisor.model("SUPERVISOR"))
        if not proposal:
            supervisor.fallbacks.append("classification")
        classifications[job] = validate_proposal(job, event.body, proposal)
        stop = holds.classification(classifications[job])
        if stop:
            if stop.hold:
                ledger.hold(engine, event, supervisor, job, stop.reason)
            if stop.escalate:
                escalations.append(dict(event_id=event.id, request_type=job, reason=stop.reason))
            if stop.skip_worker:
                blocked.add(job)
                if stop.code == "H6":
                    break
    else:
        enqueue(event.request_types + event.triggers or _assign(design.routes, scope, supervisor, {"body": event.body}))

    def execute(item):
        actor, assignments = item
        jobs = [job for job, _ in assignments]
        trace = Trace(actor, factory)
        context = dict(classification=classifications, jobs_available=list(design.routes),
                       reports=[report for _, report in assignments if report])
        try:
            run_worker(design.roles[actor], jobs, context, engine, event, trace, fail_tool)
        except Exception as exc:
            trace.end = "worker_error"
            trace.failures.append(type(exc).__name__)
        return trace, jobs

    with ThreadPoolExecutor(max_workers=2) as pool:
        while pending:
            batch, pending = pending, defaultdict(list)
            for trace, jobs in pool.map(execute, batch.items()):
                traces.append(trace)
                dispatches.append(dict(actor=trace.actor, jobs=jobs, end=trace.end))
                for report in trace.reports:
                    follow = ["human"] if report["needed"] == "human" else _assign(design.routes, scope, supervisor, report)
                    enqueue(follow, report)

    result = {key: [item for trace in traces for item in getattr(trace, key)]
              for key in ("cards", "holds", "reports", "calls", "tools", "failures", "fallbacks")}
    result.update(event_id=event.id, classifications=classifications, dispatches=dispatches, handoffs=handoffs,
                  escalations=escalations, groups=_group(result["cards"]), seconds=round(perf_counter() - start, 6),
                  failure_count=len(result["failures"]), fallback_count=len(result["fallbacks"]))
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
