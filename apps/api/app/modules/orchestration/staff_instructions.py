"""교직원 원문은 저장하지 않고 감독의 배정과 검토 결과만 한 번에 저장한다."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

from agents.compare import holds
from agents.graphs import answer
from agents.graphs.dispatch import _save
from agents.graphs.role_tools import stopped
from agents.graphs.role_worker import run_worker
from agents.guardrails.sensitive import mask_nested
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.modules.documents import ports, reply_service, tools
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope
from app.modules.requests import commands, supervisor


def _scope(conn, user, data):
    actor = commands._user(user.org_id, user.id, "teacher", "director")
    try:
        scope = build_scope(conn, user.org_id, actor, classroom_id=data.classroom_id, child_id=data.child_id)
        if actor.role == "director":
            target = dict(org_id=user.org_id, classroom_id=data.classroom_id)
            return replace(scope, teacher_id=commands.homeroom_teacher(conn, target))
        return scope
    except PermissionError:
        raise ApiError(404, "NOT_FOUND") from None


def _reply(event, item, question):
    def search(kind, query):
        with transaction() as conn:
            return mask_nested(ports.documents(conn, event.org_id, event.scope, item.work_type, kind,
                                               query[:tools.MAX_QUERY]))

    draft = answer.draft_answer(question, search, gather_tools=tools.StaffToolbox(search), today=event.scope.today,
                                who={"role": "교직원"}, reply_card=True)
    return RoleResult(item, (CardDraft("reply_draft", item.work_type, dict(draft, text=answer.card_text(draft))),))


def _verified(conn, scope, result):
    for draft in result.cards:
        if draft.kind == "reply_draft":
            try:
                checked = reply_service._verify(conn, scope, result.item.work_type, draft.payload["evidence"])
            except ValueError:
                result = replace(result, cards=(replace(draft, payload={}),))
                return stopped(result, holds.answer_gap({"no_evidence": True}))
            draft.payload["evidence_ids"] = [e["chunk_id"] for e in checked]
    return result


def _run(owners, event, data):
    item = WorkItem(1, data.work_type)
    text = supervisor.safe_body(data.body)
    fields = supervisor.validate_proposal(item.work_type, data.body, {})
    stop = holds.classification(fields)
    if stop and stop.skip_worker:
        return stopped(RoleResult(item), stop)
    reply = SimpleNamespace(draft_answer=lambda incident, job, sources: _reply(incident, job, text))
    result, = run_worker(replace(owners, reply=reply), event, [(item, text, fields)], {}, None)
    return owners.final_check(event, (stopped(result, stop),))[0]


def submit(user, data):
    org, key = user.org_id, data.source_id(user)
    with transaction() as conn:
        scope = _scope(conn, user, data)
        event = Incident(org, key, "staff_instruction", key, 1, None, scope, active_trace_id.get() or str(key))
        if store.started_design(conn, event.source_kind, key) == "a":
            return key
    owners = entry.owner_ports()
    result = _run(owners, event, data)
    with transaction() as conn:
        if _scope(conn, user, data) != scope:
            raise ApiError(404, "NOT_FOUND")
        end = datetime.now(KST) + entry.INTERVAL
        root = store.claim(conn, org, store.enqueue(conn, org, event), end)
        if root:
            dispatch_id, = store.register_items(conn, org, root, (result.item,))
            claim = store.claim(conn, org, dispatch_id, end)
            _save(replace(owners, transaction=lambda: nullcontext(conn)), event, claim, _verified(conn, scope, result), {})
    return key
