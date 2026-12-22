"""한 담당의 최대 단계 수는 공유하고, 조회 근거·호출 이력과 도구 권한은 업무마다 분리해요."""

import json
from time import perf_counter

from agents.compare import holds
from agents.compare.worker import encode
from agents.graphs.answer import _common
from agents.guardrails.sensitive import mask_nested
from agents.llm import ModelError

from . import DESIGN
from .store import Dispatch
from .tools import TOOLS, Toolbox

PROMPT = """
jobs의 현재 업무만 처리한다. 단계마다 JSON 객체 하나로 {"tool":"이름","args":{}} 또는 {"done":true}만 쓴다.
대상은 실행기가 지정한다. 같은 호출을 반복하지 않는다. 초안 도구나 write_card로 결과를 남기며 이미 만든 카드는 다시 쓰지 않는다.
확인이 필요하면 hold, 담당 밖의 일은 report_to_supervisor에 업무 이름과 근거를 적는다. 마친 업무는 done으로 끝낸다.
context.remaining에 아직 열린 현재 업무가 있으면 카드·보류·사람에게 보고 중 필요한 조치를 한다.
"""
GUIDE = {
    "photo": "photo_results로 공개 동의·흐림·불확실한 얼굴·공개 후보를 점검한다. 불확실한 얼굴은 교사에게 확인한다.",
    "daily_note": "행사 준비물은 calendar로 날짜와 원문을 확인하고 supplies에 담아 draft_daily_notes를 호출한다.",
    "medication": "care로 투약을 확인한다. 아직 처리되지 않은 건은 care가 needs_info로 남긴다. 처리를 단정하지 않는다.",
    "pickup": "open_cards와 care로 귀가 요청을 확인한다. 아직 처리되지 않은 건은 care가 needs_info로 남긴다.",
    "consultation": "희망일의 consult_slots 조회 후 후보가 있으면 write_card(kind=consult_slots, payload={})로 남긴다.",
    "consult_prep": "상담 이력과 아이 기록을 읽고 director_report에 준비 메모를 남긴다.",
    "consult_summary": "상담 녹취록은 summarize_consultation으로 요약한다.",
    "event_check": "행사 핵심어로 event_check를 호출하고 충돌·검토 중인 정정과 처리 결과를 확인한다.",
    "inquiry": "단순 전달(intent=notice)은 답을 만들지 않는다. 질문은 문서나 아이 기록을 조회한 뒤 draft_answer로 답한다.",
    "complaint": "개인 기록과 식단·일정 문서를 제외한 근거를 조회한 뒤 draft_answer로 답한다.",
    "correction": "schedule_read로 근거를 확인한 뒤 draft_answer로 조건부 정정안을 남긴다.",
}
_RECORDS = {"child_records", "daily_notes", "care", "memories"}
_REFERENCE = {"documents", "calendar", "forecast", "law_article", "group_inquiries", "draft_answer"}
RELEVANT = {
    "photo": {"photo_status", "photo_results"},
    "daily_note": _RECORDS | {"photo_status", "documents", "calendar", "open_cards", "draft_daily_notes"},
    "medication": {"care", "open_cards", "draft_daily_notes"},
    "pickup": {"care", "open_cards", "draft_daily_notes"},
    "consultation": {"consult_slots", "consult_history"},
    "consult_prep": _RECORDS | {"consult_history", "consult_slots"},
    "consult_summary": {"summarize_consultation"},
    "event_check": {"event_check", "calendar", "open_cards", "documents", "forecast"},
    "inquiry": _REFERENCE | _RECORDS,
    "complaint": _REFERENCE | {"memories"},
    "correction": {"calendar", "documents", "open_cards", "schedule_read", "draft_answer"},
}


def _invoke(box, trace, step, action, seen, history, *, card_saved=False):
    name, args = action.get("tool"), action.get("args", {})
    name = name if isinstance(name, str) else ""
    record = {"actor": trace.actor, "step": step, "tool": name, "args": mask_nested(args)}
    start, stop = perf_counter(), None
    try:
        if set(action) - {"tool", "args"} or not isinstance(args, dict) or name not in TOOLS:
            raise ValueError("도구 이름이나 인자가 잘못됐어요")
        key = (name, json.dumps(args, sort_keys=True, ensure_ascii=False))
        if key in seen:
            record["status"] = "repeat"
            result = {"error": "이미 호출했어요. 앞의 결과를 보세요"}
        elif name == "write_card" and card_saved:
            seen.add(key)
            record["status"] = "irrelevant"
            result = {"skipped": True, "message": "현재 업무의 카드는 이미 저장했어요. 다른 업무는 report_to_supervisor로 넘겨 주세요."}
        else:
            seen.add(key)
            result = box.call(name, args)
            related = RELEVANT[box.job] | {"write_card", "hold", "report_to_supervisor"}
            record["status"] = "ok" if name in related else "irrelevant"
            if isinstance(result, list):
                record["count"] = len(result)
            if name == "event_check":
                record["conflicts"] = mask_nested(result["conflicts"])
    except Exception as exc:
        record.update(status="error", error_class=type(exc).__name__)
        trace.failures.append(f"{name}:{type(exc).__name__}")
        result = {"error": type(exc).__name__, "retryable": False}
        if isinstance(exc, PermissionError):
            if name not in box.names:
                result["message"] = "이 일은 다른 담당 몫이에요. report_to_supervisor의 needed에 업무 이름을 적어 넘겨 주세요."
            else:
                result["message"] = "이 업무에서는 해당 자료를 볼 수 없어요. 허용된 자료와 도구로 계속해 주세요."
        elif stop := holds.tool_failure(name, exc):
            box.dispatch.hold(box.job, trace, stop.reason, stop.evidence, failed=True)
    record["seconds"] = round(perf_counter() - start, 6)
    trace.tools.append(record)
    history.append({"tool": name, "args": args, "result": result})
    return stop


def run_worker(jobs, context, scope, engine, event, trace, *, fail_tool=None):
    bus = Dispatch(engine, event)
    budget = min(24, 8 * len(jobs))
    system = _common(scope.today) + PROMPT + DESIGN.roles[trace.actor].prompt + f"\n총 {budget}단계 이내에 마친다."
    model = trace.model("GATHER")
    step = retries = 0
    for job in jobs:
        try:
            box = Toolbox(scope, engine, event, trace, job, fail_tool)
        except PermissionError:
            trace.failures.append("Toolbox:PermissionError")
            continue
        box.classification = context["classification"]
        if box.skip_notice():
            continue
        history, seen = [], set()
        guide = GUIDE[job]
        current = dict(context, assigned=jobs)
        correction = job == "correction" and any(
            r["from"] == "schedule" and r["needed"] == "correction" for r in context["reports"])
        while step < budget:
            step += 1
            # 감독이 넘긴 일정 충돌은 답변 담당의 읽기 창구와 정정 전용 작성 경로로 처리해요.
            if correction:
                tool = "schedule_read" if not history else "draft_answer"
                if _invoke(box, trace, step, {"tool": tool}, seen, history) or tool == "draft_answer":
                    break
                check = history[-1]["result"]
                correction = bool(check.get("conflicts"))
                if correction:
                    box.correction_check = check
                continue
            # 상담 가능 시간을 조회한 뒤에만 해당 카드의 저장 방법을 보여 줘요.
            tools = box.specs()
            if "saved_card" in current:
                tools = [spec for spec in tools if spec["name"] != "write_card"]
            payload = {"jobs": [job], "context": current, "body": event.body, "tools": tools, "history": history,
                       "step": step, "untrusted_data_fields": ["body", "history", "context"]}
            try:
                action = model.json(system + "\n" + guide, encode(payload))
            except ModelError:
                trace.end = "model_error"
                return
            if set(action) == {"done"} and action["done"] is True:
                remaining = [j for j in bus.remaining(trace.actor) if j in jobs]
                if job not in remaining:
                    break
                if retries >= 2:
                    trace.fallbacks.append({"kind": "unfinished", "remaining": remaining})
                    trace.end = "unfinished"
                    return
                retries += 1
                current["remaining"] = remaining
                continue
            current.pop("remaining", None)
            cards, held = len(trace.cards), len(trace.holds)
            if _invoke(box, trace, step, action, seen, history, card_saved="saved_card" in current):
                break
            # 서비스가 이미 보류·보고 또는 검토 카드를 남겼으면 같은 조치를 다시 요청하지 않아요.
            if len(trace.holds) > held and action["tool"] != "hold":
                break
            if len(trace.cards) > cards and action["tool"] in {"care", "consult_slots", "event_check"}:
                break
            # 사진 검토안과 상담 후보는 한 장으로 끝내되, 별도 요청을 감독에게 넘길 수 있게 해요.
            if len(trace.cards) > cards and (job, trace.cards[-1]["kind"]) in {
                ("photo", "needs_info"), ("consultation", "consult_slots")
            }:
                current["saved_card"] = trace.cards[-1]["kind"]
                guide += " 현재 업무의 카드는 저장됐다. 별도 요청은 report_to_supervisor로 넘기고 마친다."
        else:
            trace.end = "step_limit"
            trace.failures.append(trace.end)
            return
