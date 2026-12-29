"""선점한 사건을 분류하고 담당별로 병렬 실행한다. 외부 호출은 트랜잭션 밖에서 한다."""
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from itertools import groupby

from agents.compare import holds
from agents.graphs.answer import _evidence_key
from agents.graphs.role_tools import CareReview, SourceClassifier, stopped
from agents.graphs.role_worker import consultation_items, handoff_items, run_worker
from agents.graphs.work_types import ROUTES
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from agents.llm import ModelError, keep_trace
from app.modules.orchestration import flow_audit
from app.core.request_rules import RECLASSIFY_TYPES, RISK_TYPES
from app.modules.orchestration.interfaces import CardDraft, Claim, Incident, OwnerPorts, Report, RoleResult, WorkItem
from app.modules.requests.supervisor import card_risk_reason, classify_items, parent_spans, record_classification, safe_body


def _assign(model, instruction, allowed):
    needed = instruction.get("needed")
    if model:
        try:
            data = dict(jobs_available=sorted(allowed), instruction=mask_nested(instruction))
            proposal = model.json('자료 instruction에서 필요한 업무만 골라 JSON {"jobs":["업무 코드"]}로 답한다.',
                                  json.dumps(data, ensure_ascii=False))
            jobs = proposal.get("jobs") if isinstance(proposal, dict) else None
            if isinstance(jobs, list) and jobs and all(isinstance(j, str) and j in allowed for j in jobs):
                return list(dict.fromkeys(jobs))
        except (ModelError, TimeoutError, ConnectionError):
            pass
    return [needed] if isinstance(needed, str) and needed in allowed else []


def _reply_groups(initial, latest):
    """다른 업무·주제·위험 항목이나 이전 메시지 너머로 문맥을 전달하지 않는다."""
    def key(item):
        fields = initial[item]
        if (item.work_type in RECLASSIFY_TYPES and item.evidence_span and item.evidence_span[0] >= latest
                and not fields.get("handoff") and fields.get("intent") == "ask" and not holds.classification(fields)):
            return item.work_type, fields["topic_key"]

    for label, items in groupby(initial, key):
        group = tuple(items)
        if label and len(group) > 1:
            yield group


def _paragraph(result, child):
    if result.holds or result.reports or len(result.cards) != 1:
        return False
    draft, = result.cards
    data = draft.payload
    return (draft.kind == "reply_draft" and draft.purpose == result.item.work_type and draft.child_id == child
            and data.get("text") and data.get("evidence") and not data.get("partial")
            and not holds.answer_gap(data) and (data.get("check_result") or {}).get("passed") is True)


def _save_reply_group(ports, event, parts):
    """원문 위치·문단·근거 참조는 각 검토에, 한 번 보낼 문안과 전체 인용은 공개 카드에 둔다."""
    org, evidence, reviews = event.org_id, {}, []
    for claim, result in parts:
        draft, = result.cards
        ids = []
        for source in draft.payload["evidence"]:
            key = _evidence_key(source)
            ids.append(source["chunk_id"] if key[0] == "document" else key[1])
            row = evidence.setdefault(key, source.copy())
            if source["quote"] != row["quote"]:
                row["quote"] = "\n".join(dict.fromkeys([*row["quote"].splitlines(), *source["quote"].splitlines()]))
        reviews.append((claim.dispatch_id, replace(draft, payload=dict(text=draft.payload["text"], evidence_ids=ids))))
    first = parts[0][1].cards[0]
    sections = [result.cards[0].payload for _, result in parts]
    payload = dict(first.payload, evidence=list(evidence.values()),
                   text="\n".join(dict.fromkeys(p["text"] for p in sections)))
    if notes := [p["teacher_note"] for p in sections if p.get("teacher_note")]:
        payload["teacher_note"] = "\n".join(dict.fromkeys(notes))
    payload["check_attempts"] = max(p.get("check_attempts", 0) for p in sections)
    payload["check_result"] = max((p["check_result"] for p in sections), key=lambda c: c.get("attempt", 0))
    with ports.transaction() as conn:
        # 새 글이나 근거 변경으로 한 항목만 폐기될 때 앞 항목까지 반쯤 닫히지 않게 한다.
        with conn.begin_nested():
            ports.requests.get_request(conn, org, event.source_id, lock=True)
            for claim, result in sorted(parts, key=lambda pair: pair[0].dispatch_id):
                ports.store.complete(conn, org, claim, result)
            key, paragraph = reviews[0]
            ports.cards.save_review(conn, org, key, paragraph)
            card = ports.cards.save_card(conn, org, key, replace(first, payload=payload))
            for key, paragraph in reviews[1:]:
                ports.cards.save_review(conn, org, key, paragraph, card_id=card)
        return True
    return False


def _save(ports, event, claim, result, inputs):
    from app.core.constants import CARE_REQUEST_TYPES

    org, key, item = event.org_id, claim.dispatch_id, result.item
    reason = {"risk_reason": result.risk_reason} if result.risk_reason else {}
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
        drafts = result.cards
        if result.needs_info and not any(d.kind == "needs_info" for d in drafts):
            drafts += (CardDraft("needs_info", item.work_type, {"text": "\n".join(result.needs_info)}),)
        # 상담 접수의 카드는 한 장이다. 따로 부탁한 둘째 상담은 선생님이 자기 접수로 이어 갈 검토만 남긴다.
        main = item.work_type == event.request_type and not (
            item.work_type == "consultation" and item.seq > 1 and ports.store.is_ask(*args))
        for draft in drafts:
            draft = replace(draft, payload=dict(draft.payload, **reason))
            public = main and draft.kind in ("reply_draft", "consult_slots")
            card = ports.cards.save_card(*args, draft) if public else None
            ports.cards.save_review(*args, draft, card_id=card)
        reasons = [mask_sensitive(r.reason) for r in result.reports if r.needed == "human"]
        if reasons:
            ports.cards.save_review(*args, CardDraft("director_report", "human", {"summary": " / ".join(reasons), **reason}))
        elif review_holds and not drafts:
            payload = {"summary": " / ".join(mask_sensitive(h.reason) for h in review_holds),
                       "hold_codes": [h.code for h in review_holds], **reason}
            ports.cards.save_review(*args, CardDraft("director_report", item.work_type, payload))
        ports.store.summarize(conn, org, event)


def _review_pending(ports, event, claim, result):
    """전체 저장이 성공한 뒤, 최신 입력의 내부안만 검토 대기로 전환한다."""
    if (event.source_kind != "request" or result.item.work_type == event.request_type
            or not (result.cards or result.needs_info)):
        return
    from app.modules.requests.events import set_status
    from app.modules.requests.ports import latest_parent_version

    with ports.transaction() as conn:
        req = ports.requests.get_request(conn, event.org_id, event.source_id, lock=True)
        if (req.get("status") == "classified"
                and latest_parent_version(ports.requests.messages(conn, event.org_id, event.source_id)) == event.input_version):
            set_status(conn, req, "awaiting_review", action="checked", dispatch_id=str(claim.dispatch_id))


def dispatch(incident: Incident, ports: OwnerPorts, claim: Claim, *, lease_until: datetime, body="", parallel=True,
             triggers=(), supervisor=None, workers=None, inputs=None) -> tuple[RoleResult, ...]:
    """body와 inputs는 서버가 원본 판에서 읽고, workers는 담당 이름별 JSON 모델을 주입한다."""
    org, kind, inputs = incident.org_id, incident.request_type, inputs or {}
    allowed = ROUTES.keys() - {"medication", "pickup"}
    if incident.scope.guardian_id or kind:
        allowed &= {"inquiry", "consultation"}
    planner = (SourceClassifier(supervisor, kind, incident.scope.today)
               if supervisor and kind in ("medication", *RISK_TYPES) else None)
    if planner and inputs.get("asked_on"):
        planner.received = inputs["asked_on"]
    whole, pieces = classify_items(kind, body, planner or supervisor) if kind else ({}, [])
    if planner:
        # shortcut: 원문 인용은 저장하지 않는다. 재개 시 재분류가 지원되면 그때도 최신 글에서 다시 받는다.
        inputs = dict(inputs, care_gaps=planner.gaps, care_sources=planner.sources)
    masked, spans = safe_body(body), parent_spans(body)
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
    urgent_fields = next((fields for fields in [whole, *(x[2] for x in pieces)]
                          if (s := holds.classification(fields)) and s.code == "H6" and s.skip_worker), None)
    urgent = holds.classification(urgent_fields)
    if urgent:
        whole["risk_reason"] = card_risk_reason(urgent_fields)
        whole["urgency"] = "urgent"
        pieces = [(kind, (0, len(body)), whole)]
    initial = {WorkItem(i, job, span): fields for i, (job, span, fields) in enumerate(pieces, 1)}
    latest = getattr(body, "latest_start", 0)
    if kind in ("consultation", "inquiry"):
        if planner and not urgent and whole.get("intent") == "ask":
            initial = handoff_items(incident, initial, masked, latest, planner)
        initial, preferences, wanted = consultation_items(
            initial, masked, incident.scope.today, latest, planner.items if planner else (),
            messages=spans, kept=getattr(body, "kept", ()))
        inputs = dict(inputs, slot_preferences=preferences, slot_wanted=wanted, parent_messages=spans)
    next_seq = len(pieces) + 1
    bundles = list(_reply_groups(initial, latest))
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
        worker_inputs = dict(inputs, claims={item: claims[item] for item, _, _ in batch})
        return list(run_worker(ports, incident, batch, worker_inputs, (workers or {}).get(role)))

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
                        results[item] = replace(result, audit=dict(result.audit, excluded=not stop or stop.code == "H7"))
                        skipped.add(item)
                        continue
                    start, end = item.evidence_span or (0, len(masked))
                    part = "\n".join(masked[a:b] for a, b in fields["consultation_spans"]) if fields.get("consultation_spans") else masked[start:end]
                    groups[ROUTES[item.work_type]].append((item, part, fields))
                if bundles and claim in pending and conn is not None:
                    from app.modules.documents.ports import other_child_names

                    names = other_child_names(conn, dict(org_id=org, child_id=incident.scope.child_id))
                    related = {}
                    for group in bundles:
                        # 투약·귀가·건강처럼 코드가 답하는 조각은 다른 질문의 문맥으로도 AI에 보내지 않는다.
                        texts = {i: masked[slice(*i.evidence_span)] for i in group if i in claims and not initial[i].get("child_info")}
                        for item in group:
                            related[item] = tuple(t for i, t in texts.items() if i != item)
                    inputs = dict(inputs, related=related, model_names=names)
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
                            follow = WorkItem(next_seq, job, item.evidence_span)
                            if initial.get(item, {}).get("handoff") == job:
                                inputs = dict(inputs, handoff_item=follow)
                                if job == "consultation":
                                    for key in ("slot_preferences", "slot_wanted"):
                                        inputs[key] = {follow: inputs[key][item]} if item in inputs[key] else {}
                            next_seq += 1
                            paths[follow] = paths[item] | {ROUTES[job]}
                            pending[claims[item]][follow] = {"report": request, **{
                                k: v for k, v in initial.get(item, {}).items() if k == "child_info"}}
                    results[item] = replace(result, holds=prior.holds + result.holds, reports=tuple(reports))
    active = tuple(r for i, r in results.items() if i not in skipped)
    # 영민님의 마지막 점검은 이 자리에 연결한다.
    if active:
        for result in ports.final_check(incident, active):
            results[result.item] = flow_audit.checked(result, ports.final_check)
    errors = []
    linked = set()
    for group in bundles:
        if group[0].work_type != kind:
            continue
        parts = [(claims[i], results[i]) for i in group if i in claims and _paragraph(results[i], incident.scope.child_id)]
        if len(parts) > 1 and all(c.attempt == 1 for c, _ in parts):
            try:
                if _save_reply_group(ports, incident, parts):
                    linked.update(r.item for _, r in parts)
            except Exception as exc:
                errors.append(exc)
    # 원 업무의 공개 카드를 먼저 저장하고, 내부안 전이는 전체 저장 뒤로 미룬다.
    for item, result in sorted(results.items(), key=lambda pair: pair[0].work_type != kind):
        if item in linked:
            continue
        try:
            result = replace(result, risk_reason=card_risk_reason(initial.get(item, {})))
            _save(ports, incident, claims[item], result, inputs)
        except Exception as exc:
            errors.append(exc)
    if errors:
        raise ExceptionGroup("항목 저장 실패", errors)
    for item, result in results.items():
        _review_pending(ports, incident, claims[item], result)
    return tuple(results.values())
