"""오늘 마무리 감독 그래프와 격리된 가상 도구함."""

import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agents.llm import OpenAIModel, feature

MAX_ROUNDS = 8
MAX_WAITS = 3
TOOLS = (
    ("photo_status", "오늘 사진 수와 정리 상태를 읽는다"),
    ("unresolved_faces", "애매하거나 모르는 얼굴 수와 사진 ID를 읽는다"),
    ("suggest_activities", "활동 글을 제안한다"),
    ("start_drafts", "확정 활동 글로 아이별 초안을 시작한다"),
    ("draft_status", "아이별 초안 상태를 읽는다"),
    ("retry_child", "실패한 아이 한 명의 초안을 다시 쓴다"),
    ("open_requests", "오늘 알림장에 반영되지 않은 요청을 읽는다"),
    ("wait", "사진 정리를 기다린다"),
    ("finish", "확인 목록을 만들고 마친다"),
)
FORBIDDEN = {"assign", "send", "publish"}
FIXED = ["photo_status", "unresolved_faces", "suggest_activities", "start_drafts", "draft_status", "open_requests", "finish"]


class DayCloseState(TypedDict, total=False):
    classroom_id: str
    date: str
    mode: str
    activities: list
    trace: list
    review_items: list
    rounds: int
    _tool: str
    _args: dict
    _why: str
    _fallback: bool
    _retry_child: str
    _finished: bool
    confirmed: bool
    retried: list
    errors: dict


def day_close_mode(environ=None):
    value = (environ or os.environ).get("DAY_CLOSE", "off")
    return value if value in {"off", "fixed", "agent"} else "off"


class FixtureDayCloseToolbox:
    """시험 전용 도구함. 데이터는 가상 반에 한정되고 네트워크를 쓰지 않는다."""

    def __init__(self, *, photos=0, processing=0, faces=0, children=0, drafts=None, requests=0,
                 activities=None, fail_children=None):
        self.data = {"photos": photos, "processing": processing, "faces": faces, "children": children,
                     "drafts": drafts or {}, "requests": requests, "activities": activities or []}
        self.fail_children = set(fail_children or [])
        self.executed = []
        self.waits = 0
        self.retried = set()

    def specs(self):
        return [{"name": name, "description": description, "args": {}} for name, description in TOOLS]

    def call(self, name, args):
        if name in FORBIDDEN or name not in dict(TOOLS):
            raise ValueError("허용하지 않는 도구")
        if args.get("classroom_id", "class-1") != "class-1":
            raise ValueError("반 범위 밖")
        self.executed.append(name)
        if name == "photo_status":
            return {"count": self.data["photos"], "processing": self.data["processing"]}
        if name == "unresolved_faces":
            return {"count": self.data["faces"], "photo_ids": [f"photo-{i}" for i in range(self.data["faces"])]}
        if name == "suggest_activities":
            if self.data["photos"] and not self.data["activities"]:
                self.data["activities"] = ["가상 활동"]
            return {"activities": self.data["activities"]}
        if name == "start_drafts":
            return {"started": self.data["children"]}
        if name == "draft_status":
            return {"drafts": self.data["drafts"], "failed": list(self.fail_children)}
        if name == "retry_child":
            child = args.get("child_id")
            if child not in self.fail_children or child in self.retried:
                raise ValueError("재시도 범위 초과")
            self.retried.add(child)
            return {"child_id": child, "retried": True}
        if name == "open_requests":
            return {"count": self.data["requests"]}
        if name == "wait":
            if self.waits >= MAX_WAITS:
                raise ValueError("기다림 한도")
            self.waits += 1
            return {"waited": True}
        return {"finished": True}


def build_graph(checkpointer, toolbox, model=None, *, mode="agent"):
    model = model or OpenAIModel("SUPERVISOR")
    builder = StateGraph(DayCloseState)

    def init(state):
        return {"mode": mode, "trace": [], "review_items": [], "rounds": 0, "activities": state.get("activities", [])}

    def supervisor(state):
        rounds = state.get("rounds", 0) + 1
        if rounds > MAX_ROUNDS:
            state["review_items"].append("8라운드 한도에 도달해 남은 일을 확인해 주세요")
            return {"rounds": MAX_ROUNDS, "_tool": "finish", "_args": {}, "_why": "라운드 한도"}
        if state.get("mode") == "fixed":
            idx = min(rounds - 1, len(FIXED) - 1)
            tool = FIXED[idx]
            # fixed graph still pauses after suggestion; resume opens drafts
            if tool == "start_drafts" and not state.get("confirmed"):
                tool = "finish"
            return {"rounds": rounds, "_tool": tool, "_args": {}, "_why": "고정 순서"}
        payload = {"classroom_id": state["classroom_id"], "date": state["date"], "round": rounds,
                   "mode": state.get("mode"), "activities_count": len(state.get("activities", [])),
                   "trace": [{"tool": x.get("tool"), "ok": x.get("ok"), "count": x.get("count")} for x in state.get("trace", []) if x.get("step") == "tool"],
                   "review_count": len(state.get("review_items", [])), "tools": toolbox.specs(),
                   "untrusted_data_fields": ["trace"]}
        try:
            answer = model.json(_prompt(), json.dumps(payload, ensure_ascii=False))
            calls = answer.get("calls")
            if not isinstance(calls, list) or not calls or not isinstance(calls[0], dict) or not isinstance(calls[0].get("tool"), str) or not isinstance(calls[0].get("args", {}), dict):
                raise ValueError("bad format")
            tool, args = calls[0]["tool"], calls[0].get("args", {})
            if tool not in dict(TOOLS):
                return {"rounds": rounds, "_tool": "__reject__", "_args": {}, "_why": "없는/금지 도구"}
            if args.get("classroom_id", state["classroom_id"]) != state["classroom_id"]:
                return {"rounds": rounds, "_tool": "__reject__", "_args": {}, "_why": "반 범위 밖 ID"}
            return {"rounds": rounds, "_tool": tool, "_args": args, "_why": "감독 선택"}
        except Exception:
            return {"rounds": rounds, "_tool": FIXED[min(rounds - 1, len(FIXED) - 1)], "_args": {}, "_why": "감독 실패" , "_fallback": True}

    def route(state):
        return "toolbox"  # typed routing via dispatch node

    def toolbox_node(state):
        tool, args = state.get("_tool", "finish"), state.get("_args", {})
        trace = list(state.get("trace", []))
        if state.get("_fallback"):
            trace.append({"step": "fallback", "tool": tool, "why": "감독 오류 또는 형식 오류"})
        trace.append({"step": "supervisor", "tool": tool, "why": state.get("_why", "")})
        if tool == "__reject__":
            trace.append({"step": "tool", "tool": str(state.get("_why")), "ok": False, "count": 0})
            return {"trace": trace, "_tool": "finish"}
        if tool == "start_drafts" and not state.get("confirmed"):
            trace.append({"step": "tool", "tool": tool, "ok": False, "count": 0})
            return {"trace": trace, "review_items": list(state.get("review_items", [])) + ["활동 글 확인 전 초안 시작은 거절됨"], "_tool": "finish"}
        try:
            result = toolbox.call(tool, args)
            count = result.get("count", result.get("started", len(result.get("activities", [])) if isinstance(result.get("activities"), list) else 0))
            trace.append({"step": "tool", "tool": tool, "ok": True, "count": count})
            updates = {"trace": trace}
            if tool == "suggest_activities":
                updates["activities"] = result.get("activities", [])
            if tool == "unresolved_faces" and result.get("count"):
                updates["review_items"] = ["애매한 얼굴 확인"] + list(state.get("review_items", []))
            if tool == "open_requests" and result.get("count"):
                updates["review_items"] = list(state.get("review_items", [])) + ["오늘 요청이 알림장에 반영됐는지 확인"]
            if tool == "draft_status":
                for child in result.get("failed", []):
                    if child not in state.get("retried", []):
                        updates["_retry_child"] = child
                        break
                    updates["review_items"] = list(state.get("review_items", [])) + [f"아이 {child} 초안 실패"]
            if tool == "wait" and toolbox.data.get("processing", 0):
                toolbox.data["processing"] = max(0, toolbox.data["processing"] - 1)
            if tool == "finish":
                updates["_finished"] = True
            return updates
        except Exception:
            errors = dict(state.get("errors", {}))
            errors[tool] = errors.get(tool, 0) + 1
            items = list(state.get("review_items", []))
            if errors[tool] >= 2:
                items.append(f"{tool} 도구가 두 번 실패함")
            trace.append({"step": "tool", "tool": tool, "ok": False, "count": 0})
            return {"trace": trace, "errors": errors, "review_items": items}

    def confirm(state):
        answer = interrupt({"kind": "confirm_activities", "activities": state.get("activities", [])})
        return {"activities": answer.get("activities", state.get("activities", [])), "confirmed": True}

    def review(state):
        interrupt({"kind": "review", "items": state.get("review_items", []), "trace": state.get("trace", [])})
        return {}

    def route_after_tool(state):
        if state.get("_finished") or state.get("rounds", 0) > MAX_ROUNDS:
            return "confirm_or_finish"
        if state.get("_retry_child"):
            return "retry"
        if state.get("_tool") == "suggest_activities":
            return "confirm"
        if state.get("_tool") == "finish":
            return "confirm_or_finish"
        return "supervisor"

    def retry(state):
        child = state.get("_retry_child")
        done = set(state.get("retried", []))
        if child in done:
            return {"review_items": list(state.get("review_items", [])) + [f"아이 {child} 초안 실패"], "_retry_child": None}
        try:
            toolbox.call("retry_child", {"child_id": child})
        except Exception:
            pass
        return {"retried": list(done | {child}), "_retry_child": None}

    def confirm_or_finish(state):
        # suggestion already interrupts; finish always leads to review interrupt
        return {}

    builder.add_node("init", init)
    builder.add_node("supervisor", supervisor)
    builder.add_node("toolbox", toolbox_node)
    builder.add_node("confirm", confirm)
    builder.add_node("review", review)
    builder.add_node("retry", retry)
    builder.add_node("confirm_or_finish", confirm_or_finish)
    builder.add_edge(START, "init")
    builder.add_edge("init", "supervisor")
    builder.add_edge("supervisor", "toolbox")
    builder.add_conditional_edges("toolbox", route_after_tool, {"supervisor": "supervisor", "confirm": "confirm", "retry": "retry", "confirm_or_finish": "confirm_or_finish"})
    builder.add_edge("confirm", "supervisor")
    builder.add_edge("retry", "supervisor")
    builder.add_edge("confirm_or_finish", "review")
    builder.add_edge("review", END)
    return builder.compile(checkpointer=checkpointer)


@feature("오늘 마무리 감독")
def _prompt():
    from pathlib import Path
    return (Path(__file__).parents[1] / "prompts" / "day_close.md").read_text()
