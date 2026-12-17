"""선점한 사건을 분류하고 담당별로 병렬 실행한다. 외부 호출은 트랜잭션 밖에서 한다."""
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime

from agents.compare import holds
from agents.graphs.role_tools import CareReview, SourceClassifier, stopped
from agents.graphs.role_worker import run_worker
from agents.graphs.work_types import ROUTES
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from agents.llm import ModelError, keep_trace
from app.core.request_rules import RISK_TYPES
from app.modules.orchestration.interfaces import CardDraft, Claim, Incident, OwnerPorts, Report, RoleResult, WorkItem
from app.modules.requests.supervisor import classify_items, record_classification, safe_body


def _assign(model, instruction, allowed):
    needed = instruction.get("needed")
    if model:
        try:
            data = dict(jobs_available=sorted(allowed), instruction=mask_nested(instruction))
            proposal = model.json('자료 instruction에서 필요한 업무만 골라 {"jobs":["업무 코드"]}로 답한다.',
                                  json.dumps(data, ensure_ascii=False))
            jobs = proposal.get("jobs") if isinstance(proposal, dict) else None
            if isinstance(jobs, list) and jobs and all(isinstance(j, str) and j in allowed for j in jobs):
                return list(dict.fromkeys(jobs))
        except (ModelError, TimeoutError, ConnectionError):
            pass
    return [needed] if isinstance(needed, str) and needed in allowed else []


def _save(ports, event, claim, result, inputs):
    from app.core.constants import CARE_REQUEST_TYPES

    org, key, item = event.org_id, claim.dispatch_id, result.item
    with ports.transaction() as conn:
        if event.source_kind == "request":
            # 카드 재전달과 마찬가지로 접수를 배정보다 먼저 잠근다.
            req = ports.requests.get_request(conn, org, event.source_id, lock=True)
            if event.request_type in CARE_REQUEST_TYPES and (
                req["status"] in ("completed", "rejected")
                or isinstance(result, CareReview) and result.updated_at != req["updated_at"]
            ):
                result = RoleResult(item)
        args = conn, org, key
        ports.store.complete(conn, org, claim, result)
        review_holds = [h for h in result.holds if h.code != "H6"]
        for hold in review_holds:
            ports.store.add_hold(*args, hold)
        if item.work_type == "event_check" and (result.cards or any(h.code == "H1" for h in result.holds)):
            ports.schedule.event_check(*args, inputs["event_key"], inputs["facts"], inputs["conflicts"],
                                       event.input_version)
        drafts = result.cards
        if result.needs_info and not any(d.kind == "needs_info" for d in drafts):
            drafts += (CardDraft("needs_info", item.work_type, {"text": "\n".join(result.needs_info)}),)
        for draft in drafts:
            public = item.work_type == event.request_type and draft.kind in ("reply_draft", "consult_slots")
            card = ports.cards.save_card(*args, draft) if public else None
            ports.cards.save_review(*args, draft, card_id=card)
        reasons = [mask_sensitive(r.reason) for r in result.reports if r.needed == "human"]
        if reasons:
            ports.cards.save_review(*args, CardDraft("director_report", "human", {"summary": " / ".join(reasons)}))
        elif review_holds and not drafts:
            payload = {"summary": " / ".join(mask_sensitive(h.reason) for h in review_holds),
                       "hold_codes": [h.code for h in review_holds]}
            ports.cards.save_review(*args, CardDraft("director_report", item.work_type, payload))


def dispatch(incident: Incident, ports: OwnerPorts, claim: Claim, *, lease_until: datetime, body="", parallel=True,
             triggers=(), supervisor=None, workers=None, inputs=None) -> tuple[RoleResult, ...]:
    """body와 inputs는 서버가 원본 판에서 읽고, workers는 담당 이름별 JSON 모델을 주입한다."""
    org, kind, inputs = incident.org_id, incident.request_type, inputs or {}
    allowed = ROUTES.keys() - {"medication", "pickup"}
    if incident.scope.guardian_id or kind:
        allowed &= {"inquiry", "consultation"}
    planner = (SourceClassifier(supervisor, kind, incident.scope.today)
               if supervisor and kind in ("medication", *RISK_TYPES) else None)
    whole, pieces = classify_items(kind, body, planner or supervisor) if kind else ({}, [])
    if planner:
        # shortcut: 원문 인용은 저장하지 않는다. 재개 시 재분류가 지원되면 그때도 최신 글에서 다시 받는다.
        inputs = dict(inputs, care_gaps=planner.gaps, care_sources=planner.sources)
    masked = safe_body(body)
    if incident.source_kind in ROUTES:
        triggers = (*triggers, incident.source_kind)
    if not pieces and not triggers:
        if incident.scope.guardian_id:
            raise PermissionError("교직원 지시만 가능")
        triggers = _assign(supervisor, {"body": masked}, allowed)
        if not triggers:
            raise ValueError("교직원 업무 지정 필요")
    triggers = tuple(dict.fromkeys(triggers))
    assigned = {job for job, *_ in pieces}
    pieces.extend((j, None, {}) for j in triggers if j not in assigned)
    urgent = next((s for fields in [whole, *(x[2] for x in pieces)]
                   if (s := holds.classification(fields)) and s.code == "H6" and s.skip_worker), None)
    if urgent:
        whole["urgency"] = "urgent"
        pieces = [(kind, (0, len(body)), whole)]
    initial = {WorkItem(i, job, span): fields for i, (job, span, fields) in enumerate(pieces, 1)}
    paths = {item: {ROUTES[item.work_type]} for item in initial}
    pending = {claim: initial}
    claims, results, skipped = {}, {}, set()
    assigned.update(triggers)

    def register(conn, batches):
        for parent_claim, items in batches.items():
            keys = ports.store.register_items(conn, org, parent_claim, tuple(items))
            for item, key in zip(items, keys, strict=True):
                yield item, key, items[item]

    def execute(group):
        role, batch = group
        return list(run_worker(ports, incident, batch, inputs, (workers or {}).get(role)))

    with (ThreadPoolExecutor(max_workers=4) if parallel else nullcontext()) as pool:
        run_groups = pool.map if parallel else map
        while pending:
            groups = defaultdict(list)
            with ports.transaction() as conn:
                repeated = kind and not claims and record_classification(conn, ports.requests, incident, whole)
                if planner and planner.sources and not claims and incident.scope.guardian_id:
                    from app.modules.documents.answer import asked_on

                    messages = ports.requests.messages(conn, org, incident.source_id)
                    if messages and messages[-1]["id"] == incident.input_version:
                        inputs["asked_on"] = asked_on(messages[-1])
                    else:
                        inputs["care_sources"] = []
                for item, key, fields in register(conn, pending):
                    current = ports.store.claim(conn, org, key, lease_until)
                    if not current:
                        continue
                    claims[item] = current
                    stop = urgent or holds.classification(fields)
                    result = stopped(RoleResult(item), stop)
                    if repeated and item.seq == 1:
                        result = replace(result, reports=result.reports + (Report("반복 민원"),))
                    results[item] = result
                    if stop and stop.code == "H6" and stop.hold:
                        ports.store.add_hold(conn, org, key, result.holds[0])
                    if (stop and stop.skip_worker) or fields.get("intent") == "notice":
                        skipped.add(item)
                        continue
                    text = masked[slice(*item.evidence_span)] if item.evidence_span else masked
                    groups[ROUTES[item.work_type]].append((item, text, fields))
            pending = defaultdict(dict)
            for batch in run_groups(keep_trace(execute), groups.items()):
                for result in batch:
                    item = result.item
                    role, prior = ROUTES[item.work_type], results[item]
                    reports = list(prior.reports)
                    for report in result.reports:
                        reason = mask_sensitive(report.reason)
                        request = {"from": role, "needed": report.needed, "reason": reason}
                        candidates = {j for j in allowed - assigned if ROUTES[j] not in paths[item]}
                        valid = isinstance(report.needed, str) and report.needed in candidates
                        jobs = _assign(supervisor, request, candidates) if valid else []
                        reports.extend(Report(reason, job) for job in jobs or ["human"])
                        for job in jobs:
                            assigned.add(job)
                            follow = WorkItem(len(paths) + 1, job, item.evidence_span)
                            paths[follow] = paths[item] | {ROUTES[job]}
                            pending[claims[item]][follow] = {"report": request}
                    results[item] = replace(result, holds=prior.holds + result.holds, reports=tuple(reports))
    active = tuple(r for i, r in results.items() if i not in skipped)
    # 영민님의 마지막 점검은 이 자리에 연결한다.
    if active:
        for result in ports.final_check(incident, active):
            results[result.item] = result
    errors = []
    for item, result in results.items():
        try:
            _save(ports, incident, claims[item], result, inputs)
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise ExceptionGroup("항목 저장 실패", errors)
    return tuple(results.values())
