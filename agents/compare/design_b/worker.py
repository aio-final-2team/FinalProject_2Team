"""역할마다 하나의 실행 루프에서 남은 항목을 다시 읽고, 장애는 그 항목에서만 끝내요."""

import json
from itertools import count

from sqlalchemy import text

from agents.compare import holds
from agents.compare.worker import encode
from agents.graphs.answer import _common
from agents.guardrails.sensitive import mask_nested
from agents.llm import ModelError
from app.core.constants import CARE_REQUEST_TYPES

from . import ledger
from .tools import CONTROL, TOOLS, Toolbox
from .workbenches import consult_case

PROMPT = """
jobs에 남은 업무만 맡는다. 각 단계에 {"job":"업무 코드","tool":"이름","args":{}} 또는 {"done":true}로 답한다.
같은 업무에서 같은 호출을 반복하지 않는다. 결과는 초안 도구 또는 write_card로 남기고 이미 남긴 카드는 다시 쓰지 않는다.
애매하면 hold하고 독립적인 다른 일은 계속한다. 담당 밖의 일만 report_to_supervisor로 업무 이름과 근거를 보고한다.
"""
RECORDS = ("child_records", "daily_notes", "care", "memories")
REFERENCE = ("documents", "calendar", "forecast", "law_article")
RELEVANT = {
    "photo": ("photo_status", "photo_results"),
    "daily_note": (*RECORDS, "photo_status", "documents", "calendar", "open_cards", "draft_daily_notes", "note_dossier"),
    "medication": ("care", "open_cards", "draft_daily_notes"), "pickup": ("care", "open_cards", "draft_daily_notes"),
    "consultation": ("consult_slots", "consult_history"), "consult_prep": (*RECORDS, "consult_history", "consult_slots"),
    "consult_summary": ("summarize_consultation",),
    "event_check": ("event_check", "calendar", "open_cards", "documents", "forecast"),
    "inquiry": (*REFERENCE, *RECORDS, "group_inquiries", "draft_answer"),
    "complaint": (*REFERENCE, "memories", "group_inquiries", "draft_answer"),
    "correction": ("calendar", "documents", "open_cards", "event_check", "forecast"),
}


def run_worker(role, jobs, context, engine, event, trace, fail_tool):
    case = trace.actor == "consult"
    if case:
        consult_case.open_case(engine, event, jobs, scope=event.scope, classification=event.classifications)
    params = dict(event=event.id, version=event.version, actor=trace.actor, jobs=jobs)

    def remaining():
        if case:
            return consult_case.remaining(engine, event)
        with engine.connect() as conn:
            return conn.scalars(text("""
                SELECT job FROM design_b.dispatches WHERE event_id=:event AND version=:version AND actor=:actor
                AND job=ANY(:jobs) AND status='pending' ORDER BY id
            """), params).all()

    def close(job, status):
        if case:
            consult_case.close_item(engine, event, job, status)
        else:
            with engine.begin() as conn:
                conn.execute(text("""
                    UPDATE design_b.dispatches SET status=:status WHERE event_id=:event AND version=:version
                    AND actor=:actor AND job=:job AND status='pending'
                """), dict(params, job=job, status=status))
                if job in CARE_REQUEST_TYPES:
                    conn.execute(text("""
                        UPDATE design_b.note_cases SET status=:status
                        WHERE event_id=:event AND version=:version AND job=:job AND status='pending'
                    """), dict(params, job=job, status=status))

    assigned = set(jobs)
    instruction = _common(event.scope.today) + PROMPT
    box = Toolbox(event.scope, engine, event, trace, fail_tool, job=jobs[0])
    history, seen, retries = [], set(), 0
    care_jobs = [job for job in jobs if job in CARE_REQUEST_TYPES]
    model = trace.model("GATHER")
    for step in count(1):
        pending = remaining()
        if not pending:
            return
        # 사건철에 새로 열린 업무만 예산에 더하고, 끝난 업무도 한 번씩만 세요.
        assigned.update(pending)
        budget = min(24, 8 * len(assigned))
        if step > budget:
            trace.end = "step_limit"
            trace.failures.append(trace.end)
            return
        system = instruction + f"최대 {budget}단계다. " + role.prompt
        context["remaining"] = pending
        payload = dict(jobs=pending, context=context, body=event.body, tools=box.specs(), history=history,
                       step=step, untrusted_data_fields=["body", "history", "context"])
        # 투약·귀가는 모델이 처음 응답하기 전에 업무별로 당일 기록을 같은 도구 경계에서 확인해요.
        if care_jobs:
            action = dict(job=care_jobs.pop(0), tool="care", args={})
        else:
            try:
                action = model.json(system, encode(payload))
            except ModelError:
                trace.end = "model_error"
                return
        if set(action) == {"done"} and action["done"] is True:
            # 보류하지 않은 자동 확인 카드는 여기서 마치고, 카드가 없는 업무에는 끝내기 관문을 유지해요.
            for job in pending:
                if job in box.care_reviews:
                    close(job, "done")
            pending = [job for job in pending if job not in box.care_reviews]
            if not pending:
                return
            if retries >= 2:
                trace.fallbacks.append(dict(kind="unfinished", jobs=pending))
                return
            retries += 1
            continue
        name, args = action.get("tool"), action.get("args", {})
        name = name if isinstance(name, str) else ""
        # 기존 호출 스크립트는 job 없이 호출해요. 전용 도구가 가리키는 항목을 우선해요.
        implied = next((j for j in pending if name in RELEVANT[j]), pending[0])
        # 공통 도구는 직전 조회가 속한 열린 항목에서 이어가요.
        if name in CONTROL and box.job in pending:
            implied = box.job
        job = action.get("job", implied)
        key = (job, name, json.dumps(args, sort_keys=True))
        record = dict(actor=trace.actor, step=step, tool=name, args=mask_nested(args), seconds=0.0)
        reply = name == "draft_answer" or (name == "write_card" and isinstance(args, dict) and args.get("kind") == "reply_draft")
        # 등록된 다른 역할의 도구는 Toolbox.call에서 실행 전에 권한을 검사해요.
        if (job not in pending or set(action) - {"job", "tool", "args"} or not isinstance(args, dict) or name not in TOOLS
                or (reply and name in role.tools and job not in ("inquiry", "complaint", "correction"))):
            trace.tools.append(dict(record, status="error", error_class="ValueError"))
            trace.failures.append(f"{name}:ValueError")
            result = {"error": "남은 업무와 도구 인자를 확인하세요"}
        elif key in seen:
            trace.tools.append(dict(record, status="repeat"))
            result = {"error": "이미 호출했어요. 앞의 결과를 보세요"}
        else:
            seen.add(key)
            box.step, box.job = step, job
            cards, held = len(trace.cards), len(trace.holds)
            relevant = name in (*CONTROL, "case_status", *RELEVANT[job])
            try:
                result = box.call(name, args, status="ok" if relevant else "irrelevant")
            except Exception as exc:
                tool = trace.tools[-1]["tool"]
                trace.failures.append(f"{tool}:{type(exc).__name__}")
                result = {"error": type(exc).__name__, "retryable": False}
                stop = holds.tool_failure(tool, exc)
                if isinstance(exc, PermissionError):
                    result["message"] = (
                        "이 일은 다른 담당 몫이니 report_to_supervisor로 업무 이름과 근거를 넘기세요."
                        if tool not in role.tools else
                        "이 업무에서는 해당 조회가 거절됐어요. 허용된 자료로 계속하세요."
                    )
                if stop:
                    ledger.hold(engine, event, trace, job, stop.reason)
                    context.setdefault("stopped", {})[job] = stop.reason
                    close(job, "failed")
                    continue
            else:
                if name == "hold" or (not case and len(trace.holds) > held):
                    close(job, "held")
                elif name == "report_to_supervisor" and args.get("needed") == "human":
                    close(job, "skipped")
                elif not case and len(trace.cards) > cards and job not in box.care_reviews:
                    close(job, "done")
        history.append(dict(job=job, tool=name, args=args, result=result))
