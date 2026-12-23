"""오늘 마무리 진행 그래프와 반·날짜에 묶인 가상 도구함."""

import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agents.ask import NO_PERSON, Door
from agents.llm import ModelError, feature

MAX_ADVANCES = 20
RETRYABLE_CODES = {"SAVE_FAILED", "UPSTREAM_UNAVAILABLE"}
TOOL_NAMES = (
    "photo_status",
    "suggest_activities",
    "start_drafts",
    "draft_status",
    "regenerate_drafts",
    "open_requests",
)
TOOL_LABELS = {
    "photo_status": "사진 상태",
    "suggest_activities": "활동 제안",
    "start_drafts": "초안 시작",
    "draft_status": "초안 상태 확인",
    "regenerate_drafts": "초안 다시 만들기",
    "open_requests": "요청 확인",
}


class DayCloseState(TypedDict, total=False):
    classroom_id: str
    date: str
    mode: str
    activities: list
    activity_items: list
    memo_count: int
    confirmed: bool
    suggestion_saved: bool
    photo_status: dict
    draft_status: dict
    requests: dict
    trace: list
    review_items: list
    stage: str
    options: list
    counts: dict
    status: str
    stop: str | None
    fallback: bool
    blocked: list
    retry_counts: dict
    regenerate_used: bool
    advance_count: int
    _next: str


def day_close_mode(environ=None):
    value = (environ or os.environ).get("DAY_CLOSE", "off")
    return value if value in {"off", "fixed", "agent"} else "off"


class FixtureDayCloseToolbox:
    """격리된 가상 반. 실행 범위는 생성 시 고정되고 call은 도구 이름만 받는다."""

    def __init__(self, classroom_id, date, user, *, photos=0, processing=0, faces=0,
                 delay_minutes=0, memo_count=0, children=0, draft_exists=False,
                 draft_states=None, draft_failed=0, sent=0, requests=0, activities=None,
                 fail=None):
        self.classroom_id = str(classroom_id)
        self.date = str(date)
        self.user = str(user)
        self.data = {
            "photos": photos, "processing": processing, "faces": faces,
            "delay_minutes": delay_minutes, "memo_count": memo_count, "children": children,
            "draft_exists": draft_exists, "draft_states": draft_states or {},
            "draft_failed": draft_failed, "sent": sent, "requests": requests,
            "activities": activities,
        }
        self.fail = dict(fail or {})
        self.failures = {}
        self.executed = []
        self.trace_no = 0

    def specs(self):
        return [{"name": name, "description": TOOL_LABELS[name]} for name in TOOL_NAMES]

    def snapshot(self):
        states = {status: 0 for status in ("draft", "needs_check", "ready", "sent")}
        states.update(self.data["draft_states"])
        return {
            "photo_count": self.data["photos"], "ready_count": self.data["photos"] if not self.data["processing"] else 0,
            "processing_count": self.data["processing"], "blurry_count": 0,
            "ambiguous_face_count": self.data["faces"], "unknown_face_count": 0,
            "delay_minutes": self.data["delay_minutes"], "memo_count": self.data["memo_count"],
            "has_input": self.data["draft_exists"], "has_activity_input": self.data["draft_exists"],
            "suggestion_saved": self.data["activities"] is not None,
            "input_status": "queued" if any(states.get(key, 0) for key in ("queued", "running")) else "succeeded" if self.data["draft_exists"] else None,
            "draft_states": states, "draft_failed_count": self.data["draft_failed"],
            "sent_count": self.data["sent"], "child_count": self.data["children"],
            "request_count": self.data["requests"],
        }

    def call(self, name, *, activity_items=None):
        if name not in TOOL_NAMES:
            return self._failure("INVALID_TOOL", "도구를 사용할 수 없어요")
        if name == "start_drafts" and not activity_items:
            return self._failure("INVALID_STATE", "확정 활동이 없어 초안을 시작할 수 없어요")
        self.executed.append(name)
        if name in self.fail:
            seen = self.failures.get(name, 0)
            self.failures[name] = seen + 1
            configured = self.fail[name]
            code = configured[seen] if isinstance(configured, (tuple, list)) and seen < len(configured) else configured if isinstance(configured, str) and seen == 0 else None
            if code:
                return self._failure(code, f"{TOOL_LABELS[name]}을 하지 못했어요")
        self.trace_no += 1
        data = self._run(name, activity_items)
        return {"ok": True, "data": data, "trace_id": f"fixture-{self.trace_no}"}

    @staticmethod
    def _failure(code, message):
        return {"ok": False, "error": {"code": code, "message": message,
                                          "retryable": code in RETRYABLE_CODES}}

    def _run(self, name, activity_items):
        if name == "photo_status":
            snap = self.snapshot()
            return {key: snap[key] for key in ("photo_count", "ready_count", "processing_count", "blurry_count",
                                                 "ambiguous_face_count", "unknown_face_count", "delay_minutes")}
        if name == "suggest_activities":
            if self.data["activities"] is None:
                self.data["activities"] = ["가상 활동 제안"] if self.data["photos"] else []
            return {"activities": self.data["activities"]}
        if name == "start_drafts":
            if not activity_items:
                return {"error": "확정 활동이 없어 초안을 시작할 수 없어요"}
            self.data["draft_exists"] = True
            self.data["draft_states"] = {"queued": self.data["children"]}
            return {"started": self.data["children"]}
        if name == "draft_status":
            snap = self.snapshot()
            return {key: snap[key] for key in ("has_input", "input_status", "draft_states", "draft_failed_count",
                                                 "sent_count", "child_count")}
        if name == "regenerate_drafts":
            self.data["draft_failed"] = 0
            self.data["draft_states"] = {"queued": self.data["children"]}
            return {"regenerated": self.data["children"]}
        if name == "open_requests":
            return {"count": self.data["requests"]}
        return {}


def observe(toolbox, state):
    """현재 단계를 수와 상태만으로 계산한다."""
    data = toolbox.snapshot()
    states = data["draft_states"]
    counts = {
        "photos": data["photo_count"], "processing": data["processing_count"],
        "faces": data["ambiguous_face_count"] + data["unknown_face_count"],
        "delay_minutes": data["delay_minutes"], "memo_count": data["memo_count"],
        "draft_failed": data["draft_failed_count"], "drafts": sum(states.values()),
        "sent": data["sent_count"], "requests": data["request_count"],
    }
    writing = data["input_status"] in ("queued", "running") or any(states.get(key, 0) for key in ("queued", "running"))
    if data["child_count"] and data["sent_count"] >= data["child_count"]:
        stage, options = "sent", []
    elif data["has_input"] and not writing:
        stage = "review"
        options = ["regenerate_drafts", "finish"] if counts["draft_failed"] and not state.get("regenerate_used") else ["finish"]
    elif data["has_input"] and writing:
        stage, options = "drafts", []
    elif data["processing_count"] and data["photo_count"]:
        stage = "photos"
        options = ["confirm_activities"] if data["delay_minutes"] >= 10 else []
    else:
        stage = "activities"
        if state.get("confirmed"):
            options = ["start_drafts"]
        elif not state.get("suggestion_saved") and (data["photo_count"] or counts["memo_count"]):
            options = ["suggest_activities", "confirm_activities"]
        else:
            options = ["confirm_activities"]
    options = [option for option in options if option not in state.get("blocked", [])]
    return {"stage": stage, "options": options, "counts": counts}

def _thread_id(classroom_id, date):
    return f"day_close:{classroom_id}:{date}"


def _config(classroom_id, date):
    return {"configurable": {"thread_id": _thread_id(classroom_id, date)}}


def _result(state):
    return {
        "status": state.get("status", "running"),
        "stop": state.get("stop"),
        "stage": state.get("stage"),
        "trace": list(state.get("trace", [])),
        "review_items": list(state.get("review_items", [])),
    }


def build_graph(checkpointer, toolbox, model=None, *, mode=None):
    mode = day_close_mode() if mode is None else mode
    model = model or Door("오늘 마무리", NO_PERSON)
    builder = StateGraph(DayCloseState)

    @feature("오늘 마무리 진행")
    def drive(state):
        current = dict(state)
        review_refreshed = False
        photo_refreshed = False
        current["advance_count"] = current.get("advance_count", 0) + 1
        current.setdefault("trace", [])
        current.setdefault("review_items", [])
        current.setdefault("blocked", [])
        current.setdefault("retry_counts", {})
        current["status"] = "running"
        current["stop"] = None
        if current["advance_count"] > MAX_ADVANCES:
            current["review_items"].append("진행 한도에 도달해 남은 일을 확인해 주세요")
            current["status"], current["stop"], current["stage"], current["_next"] = "paused", "review", "review", "review"
            return current

        while True:
            if not photo_refreshed:
                photo_result = toolbox.call("photo_status")
                _record_tool(current, "photo_status", photo_result)
                if photo_result["ok"]:
                    current["photo_status"] = photo_result["data"]
                elif _handle_failure(current, "photo_status", photo_result):
                    current.update(status="waiting", _next="end")
                    return current
                photo_refreshed = True
            view = observe(toolbox, current)
            stage, options = view["stage"], [o for o in view["options"] if o not in current["blocked"]]
            if stage == "review" and not review_refreshed:
                for read_tool in ("draft_status", "open_requests"):
                    if read_tool in current["blocked"]:
                        continue
                    read_result = toolbox.call(read_tool)
                    _record_tool(current, read_tool, read_result)
                    if not read_result["ok"]:
                        if _handle_failure(current, read_tool, read_result):
                            current.update(status="waiting", _next="end")
                            return current
                    elif read_tool == "draft_status":
                        current["draft_status"] = read_result["data"]
                    else:
                        current["requests"] = read_result["data"]
                review_refreshed = True
                view = observe(toolbox, current)
                stage, options = view["stage"], [o for o in view["options"] if o not in current["blocked"]]
            current.update(stage=stage, options=options, counts=view["counts"])
            if stage == "sent":
                current.update(status="done", stop=None, _next="end")
                return current
            if stage == "photos" and not options:
                current.update(status="waiting", _next="end")
                return current
            if stage == "drafts":
                if "draft_status" in current["blocked"]:
                    _add_review_items(current, toolbox)
                    current.update(status="paused", stop="review", stage="review", _next="review")
                    return current
                draft_result = toolbox.call("draft_status")
                _record_tool(current, "draft_status", draft_result)
                if draft_result["ok"]:
                    current["draft_status"] = draft_result["data"]
                    current.update(stage="drafts", status="waiting", _next="end")
                    return current
                if _handle_failure(current, "draft_status", draft_result):
                    current.update(status="waiting", _next="end")
                    return current
                continue
            if not options:
                # `activities` with no work is a true zero-option waiting state.
                current.update(status="waiting", _next="end")
                return current
            if len(options) == 1:
                action, why = options[0], "코드가 정한 다음 단계"
            elif current.get("fallback") or current.get("mode") != "agent":
                action, why = options[0], "정해진 순서로 이어감"
            else:
                payload = {"stage": stage, "options": options, "counts": view["counts"]}
                try:
                    answer = model.json(_prompt(), json.dumps(payload, ensure_ascii=False))
                    action = answer.get("action") if isinstance(answer, dict) else None
                    why = answer.get("why") if isinstance(answer, dict) else None
                    if action not in options:
                        reason = "not_in_options"
                    elif not isinstance(why, str):
                        reason = "bad_why"
                    else:
                        reason = None
                except ModelError as error:
                    reason = f"model_error:{error}"
                except Exception as error:
                    reason = f"model_error:{type(error).__name__}"
                if reason:
                    current["trace"].append({"step": "day_close", "rejected": "선택 거절", "reason": reason})
                    current["fallback"] = True
                    action, why = options[0], "정해진 순서로 이어감"
            current["trace"].append({"step": "day_close", "stage": stage, "options": options, "chosen": action, "why": why})
            if action == "confirm_activities":
                if stage == "photos" and "사진 정리가 늦어요" not in current["review_items"]:
                    current["review_items"].insert(0, "사진 정리가 늦어요")
                current.update(status="paused", stop="activities", _next="activities")
                return current
            if action == "finish":
                _add_review_items(current, toolbox)
                current.update(status="paused", stop="review", _next="review")
                return current
            if action in current["blocked"]:
                continue
            tool_result = toolbox.call(action, activity_items=current.get("activity_items") if action == "start_drafts" else None)
            _record_tool(current, action, tool_result)
            if not tool_result["ok"]:
                if _handle_failure(current, action, tool_result):
                    current.update(status="waiting", _next="end")
                    return current
                continue
            data = tool_result["data"]
            if action == "photo_status":
                current["photo_status"] = data
            elif action == "suggest_activities":
                current["activities"] = data.get("activities", [])
                current["suggestion_saved"] = True
            elif action == "start_drafts":
                current["draft_status"] = {"states": {"queued": data.get("started", 0)}, "has_input": True,
                                           "draft_failed": 0, "sent": 0, "children": data.get("started", 0)}
            elif action == "draft_status":
                current["draft_status"] = data
            elif action == "regenerate_drafts":
                current["regenerate_used"] = True
                current["draft_status"] = {**data, "states": {"queued": data.get("regenerated", 0)}, "has_input": True}
            elif action == "open_requests":
                current["requests"] = data
            if action == "suggest_activities":
                continue
            if action == "regenerate_drafts":
                continue
            if stage == "review":
                _add_review_items(current, toolbox)
                current.update(status="paused", stop="review", _next="review")
                return current
            if action == "start_drafts":
                current.update(status="waiting", _next="end")
                return current

    def confirm_activities(state):
        answer = interrupt({"stop": "activities", "activities": state.get("activities", []), "review_items": state.get("review_items", [])})
        items = answer.get("activity_items", []) if isinstance(answer, dict) else []
        return {"activity_items": items, "activities": items, "confirmed": True, "suggestion_saved": True,
                "review_items": list(state.get("review_items", []))}

    def review(state):
        interrupt({"stop": "review", "review_items": state.get("review_items", [])})
        return {"status": "done", "stop": None, "_next": "end"}

    def after_drive(state):
        return state.get("_next", "end")

    builder.add_node("drive", drive)
    builder.add_node("confirm_activities", confirm_activities)
    builder.add_node("review", review)
    builder.add_edge(START, "drive")
    builder.add_conditional_edges("drive", after_drive, {"activities": "confirm_activities", "review": "review", "end": END})
    builder.add_edge("confirm_activities", "drive")
    builder.add_edge("review", END)
    compiled = builder.compile(checkpointer=checkpointer)
    return _bind_graph(compiled, toolbox, mode)


def _record_tool(state, name, result):
    row = {"step": "tool", "tool": name, "ok": result["ok"],
           "trace_id": result.get("trace_id") or result.get("error", {}).get("trace_id")}
    if not result["ok"]:
        row["error"] = result["error"]["code"]
    state["trace"].append(row)


def _handle_failure(state, name, result):
    error = result["error"]
    if error["retryable"] and state["retry_counts"].get(name, 0) < 1:
        state["retry_counts"][name] = state["retry_counts"].get(name, 0) + 1
        return True
    state["blocked"].append(name)
    message = f"{TOOL_LABELS.get(name, name)}을 하지 못했어요"
    if message not in state["review_items"]:
        state["review_items"].append(message)
    return False


def _add_review_items(state, toolbox):
    data = toolbox.snapshot()
    face_count = data["ambiguous_face_count"] + data["unknown_face_count"]
    if face_count:
        text = f"애매하거나 모르는 얼굴 {face_count}개를 확인해 주세요"
        if text not in state["review_items"]:
            state["review_items"].insert(0, text)
    requests = (state.get("requests") or {}).get("count", data["request_count"])
    if requests and "오늘 요청이 반영됐는지 확인해 주세요" not in state["review_items"]:
        state["review_items"].append("오늘 요청이 반영됐는지 확인해 주세요")
    if data["draft_failed_count"] and "실패한 초안이 남아 있어요" not in state["review_items"]:
        state["review_items"].append("실패한 초안이 남아 있어요")


def _prompt():
    from pathlib import Path

    return (Path(__file__).parents[1] / "prompts" / "day_close.md").read_text()


def start(graph, classroom_id, date):
    config = _config(classroom_id, date)
    snapshot = graph.get_state(config)
    if snapshot.values:
        return _result(snapshot.values)
    initial = {"classroom_id": str(classroom_id), "date": str(date), "mode": getattr(graph, "_day_close_mode", "agent"),
               "activities": [], "activity_items": [], "confirmed": False, "suggestion_saved": False,
               "memo_count": 0, "trace": [], "review_items": [], "blocked": [], "retry_counts": {},
               "regenerate_used": False, "advance_count": 0}
    # Bind fixture context metadata without accepting model-supplied scope.
    toolbox = getattr(graph, "_day_close_toolbox", None)
    if toolbox is not None:
        if str(toolbox.classroom_id) != str(classroom_id) or str(toolbox.date) != str(date):
            raise ValueError("도구함 반·날짜 범위가 다릅니다")
        initial_snapshot = toolbox.snapshot()
        initial["memo_count"] = initial_snapshot["memo_count"]
        initial["suggestion_saved"] = initial_snapshot["suggestion_saved"]
    return _result(graph.invoke(initial, config))


def advance(graph, classroom_id, date):
    config = _config(classroom_id, date)
    snapshot = graph.get_state(config)
    if not snapshot.values:
        return start(graph, classroom_id, date)
    return _result(graph.invoke({"_advance": True}, config))


def resume(graph, classroom_id, date, answer):
    config = _config(classroom_id, date)
    return _result(graph.invoke(Command(resume=answer), config))


def _bind_graph(graph, toolbox, mode):
    graph._day_close_toolbox = toolbox
    graph._day_close_mode = mode
    return graph


def _build(checkpointer, toolbox, model, mode):
    # Closures keep the fixture/model explicit and the graph checkpoint carries state only.
    compiled = build_graph(checkpointer, toolbox, model, mode=mode)
    return _bind_graph(compiled, toolbox, mode)
