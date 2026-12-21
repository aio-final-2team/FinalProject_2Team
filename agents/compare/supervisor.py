"""사건을 담당별로 나눠 실행하고, 초안을 다시 쓰지 않고 사건·대상·산출물별로 묶어요."""

import json
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from time import perf_counter

from agents.compare.registry import Scope
from agents.compare.worker import Role, Trace, encode, run_worker
from agents.graphs.answer import _common
from agents.llm import ModelError
from app.modules.requests.supervisor import classify_request, validate_proposal


@dataclass(frozen=True)
class Event:
    id: str
    body: str
    request_types: tuple[str, ...] = ()  # 학부모가 선택한 유형. 복합 접수면 여러 개예요.
    triggers: tuple[str, ...] = ()  # 시각·사건으로 바로 깨는 일
    version: int = 1


@dataclass(frozen=True)
class Design:
    roles: dict[str, Role]
    routes: dict[str, str]  # 업무 이름 → 담당
    relevant: dict[str, tuple[str, ...]] = field(default_factory=dict)  # 업무별 관련 도구. 실행 권한과 별개예요.


def _job_label(value):
    """업무 코드만 남기고 제안에 섞인 자유 문장·식별자는 저장하지 않아요."""
    if not isinstance(value, str):
        return f"<{type(value).__name__}>"
    return value if re.fullmatch("[a-z_]{1,40}", value) else "[가림]"


def _assign(design, scope, trace, instruction):
    prompt = _common(scope.today) + """
교직원 요청 또는 일꾼 보고에서 남은 업무를 분류한다. jobs_available에 있는 업무 코드만 골라
{"jobs":["업무 코드"]} 형태의 JSON 객체 하나로 답한다. jobs는 비어 있지 않은 문자열 배열이다.
보고의 needed는 필요한 업무의 후보이며 from은 보고자다. 담당자 배정과 중복 제거는 코드가 처리한다.
사람이 처리해야 할 긴급 건은 {"jobs":["human"]}이다.
"""
    rejected = None
    try:
        proposal = trace.model("SUPERVISOR").json(prompt, encode({
            "jobs_available": list(design.routes), "instruction": instruction, "untrusted_data_fields": ["instruction"]}))
        jobs = proposal.get("jobs")
        if not isinstance(jobs, list):
            reason = "invalid_jobs" if "jobs" in proposal else "missing_jobs"
            rejected = {k: _job_label(proposal[k]) for k in ("jobs", "job", "role", "actor") if k in proposal}
        elif not jobs:
            reason, rejected = "empty_jobs", {"jobs": []}
        elif any(not isinstance(j, str) or (j not in design.routes and j != "human") for j in jobs):
            reason = "actor_instead_of_job" if any(j in design.routes.values() and j not in design.routes
                                                   for j in jobs if isinstance(j, str)) else "unknown_job"
            rejected = {"jobs": [_job_label(j) for j in jobs[:16]]}
        else:
            return list(dict.fromkeys(jobs))
    except ModelError as exc:
        reason = "invalid_json" if exc.format else "model_error"
    needed = instruction.get("needed")
    fallback = [needed] if needed in design.routes else ["human"]
    trace.fallbacks.append({"kind": "assignment", "reason": reason, "proposal": rejected, "fallback": fallback})
    return fallback


def _group(cards):
    """중복도 채점할 수 있게 원본은 모두 보존해요."""
    groups = defaultdict(list)
    for index, card in enumerate(cards):
        purpose = card["draft"].get("purpose")
        key = (card["event_id"], card["version"], card["classroom_id"], card["child_id"],
               card["kind"], purpose if isinstance(purpose, str) else None)
        groups[key].append(index)
    return [{"event_id": event, "version": version, "classroom_id": classroom, "child_id": child,
             "kind": kind, "purpose": purpose, "card_indices": indices}
            for (event, version, classroom, child, kind, purpose), indices in groups.items()]


def supervise(design: Design, event: Event, scope: Scope, engine, model_factory, *, fail_tool=None):
    """한 사건을 동기 실행해요. model_factory(role, calls)는 실행별로 주입해요."""
    start = perf_counter()
    supervisor = Trace("supervisor", model_factory)
    traces = [supervisor]
    classifications, dispatches, handoffs, escalations = {}, [], [], []
    pending, seen = defaultdict(list), set()

    def enqueue(jobs, report=None):
        source = report["from"] if report else None
        if "human" in jobs:
            escalations.append(report or {"event_id": event.id, "reason": "human"})
            return
        targets = set()
        for job in jobs:
            if job not in design.routes:
                supervisor.failures.append(f"unknown_job:{job}")
                escalations.append({"event_id": event.id, "reason": "unknown_job"})
                continue
            if job in seen:  # 같은 사건·버전의 업무를 재배정하며 순환하지 않아요.
                continue
            seen.add(job)
            actor = design.routes[job]
            pending[actor].append((job, report))
            if source and source != actor and actor not in targets:
                handoffs.append({"event_id": event.id, "from": source, "to": actor, "job": job})
                targets.add(actor)

    for kind in dict.fromkeys(event.request_types):
        proposed = classify_request(kind, event.body, supervisor.model("SUPERVISOR"))
        if not proposed:
            supervisor.fallbacks.append("classification")
        fields = validate_proposal(kind, event.body, proposed)
        classifications[kind] = fields
        if fields.get("risk_level") == "urgent" or fields["urgency"] == "urgent":
            escalations.append({"event_id": event.id, "reason": "urgent", "request_type": kind})
            break
        if fields.get("risk_level") == "uncertain":
            supervisor.holds.append({"event_id": event.id, "reason": "uncertain"})

    if not escalations:
        initial = [*event.request_types, *event.triggers]
        enqueue(initial or _assign(design, scope, supervisor, {"body": event.body}))

    def execute(item):
        actor, assignments = item
        jobs = [job for job, _ in assignments]
        reports = [r for _, r in assignments if r]
        trace = Trace(actor, model_factory)
        context = {"classification": classifications, "reports": reports, "jobs_available": list(design.routes)}
        relevant = None
        if all(job in design.relevant for job in jobs):
            relevant = {name for job in jobs for name in design.relevant[job]}
        try:
            run_worker(design.roles[actor], jobs, context, scope, engine, event, trace,
                       fail_tool=fail_tool, relevant_tools=relevant)
        except Exception as exc:  # 한 담당의 예외가 독립된 초안을 지우지 않아요.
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
                    follow = ["human"] if report["needed"] == "human" else _assign(design, scope, supervisor, report)
                    enqueue(follow, report)

    result = {key: [item for trace in traces for item in getattr(trace, key)]
              for key in ("cards", "holds", "reports", "calls", "tools", "failures", "fallbacks")}
    result.update(event_id=event.id, classifications=classifications, dispatches=dispatches, handoffs=handoffs,
                  escalations=escalations, groups=_group(result["cards"]), seconds=round(perf_counter() - start, 6),
                  failure_count=len(result["failures"]), fallback_count=len(result["fallbacks"]))
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
