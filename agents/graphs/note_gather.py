"""알림장용 아이별 자료 찾기. 실제 자료 접근은 호출자가 주입하는 도구함이 맡는다."""

import json
import logging
from pathlib import Path

from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from agents.graphs.search_audit import gathered
from agents.llm import OpenAIModel

MAX_ROUNDS = 2
MAX_CALLS = 3
PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "note_gather.md"
log = logging.getLogger(__name__)


def gather(child_name, note_date, teacher_memo, toolbox, model=None, *, trace=None, who=None):
    """아이 한 명의 날짜 범위 자료를 모은다. 실패하면 None, 성공하면 신뢰하지 않은 조각 목록."""
    trace = trace if trace is not None else []
    model = model if model is not None else OpenAIModel("GATHER")
    try:
        specs = toolbox.specs()
    except Exception as error:  # noqa: BLE001 - 도구 목록 오류도 고정 입력으로 돌아간다
        log.warning("알림장 자료 도구 목록 실패 error_type=%s", type(error).__name__)
        trace.append({"step": "gather", "tools": [], "count": 0, "result": "failed",
                      "reason": "specs_error"})
        return gathered(toolbox, "daily_note", 0, (), ())
    allowed = {spec["name"] for spec in specs}
    seen, found, summary, tools_used = set(), [], [], []
    system = PROMPT.read_text(encoding="utf-8")
    if who is not None:
        from agents.situation import lines, pick
        context = pick("note", who)
        system += "\n\n## 지금 상황\n" + "\n".join(lines(context, event_day=note_date, event_label="알림장 날짜"))
    for round_no in range(1, MAX_ROUNDS + 1):
        request = {"child_name": mask_sensitive(child_name), "date": note_date,
                   "teacher_memo": mask_sensitive(teacher_memo or ""), "tools": specs,
                   "found": mask_nested(summary), "round": round_no,
                   "untrusted_data_fields": ["teacher_memo", "found"]}
        try:
            answer = model.json(system, json.dumps(request, ensure_ascii=False, default=str))
        except Exception as error:  # noqa: BLE001 - 모델 원문 대신 오류 종류만 기록한다
            trace.append({"step": "gather", "tools": tools_used, "count": len(found), "result": "failed",
                          "reason": f"model_error:{type(error).__name__}"})
            return gathered(toolbox, "daily_note", round_no, seen, summary)
        calls = answer.get("calls") if isinstance(answer, dict) else None
        if not isinstance(calls, list) or any(
                not isinstance(call, dict) or not isinstance(call.get("tool"), str) for call in calls):
            reason = "bad_calls_shape"
        elif any("args" in call and call["args"] not in (None, "") and not isinstance(call["args"], dict)
                 for call in calls):
            reason = "bad_args_type"
        elif "done" in answer and not isinstance(answer["done"], bool):
            reason = "bad_done_type"
        else:
            reason = None
        if reason:
            trace.append({"step": "gather", "tools": tools_used, "count": len(found), "result": "failed",
                          "reason": reason})
            return gathered(toolbox, "daily_note", round_no, seen, summary)
        for call in calls[:MAX_CALLS]:
            name, args = call["tool"], call.get("args")
            if args is None or args == "":
                args = {}
            if name not in allowed:
                summary.append({"tool": name[:40], "error": "없는 도구예요"})
                continue
            signature = (name, json.dumps(args, ensure_ascii=False, sort_keys=True, default=str))
            if signature in seen:
                summary.append({"tool": name, "args": args, "repeat": "이미 부른 호출이에요"})
                continue
            seen.add(signature)
            try:
                chunks = toolbox.call(name, args)
            except ValueError as error:
                summary.append({"tool": name, "args": args, "error": str(error)})
                continue
            except Exception as error:  # noqa: BLE001 - 도구 오류는 고정 입력 흐름으로 돌아간다
                log.warning("알림장 자료 찾기 실패 tool=%s error_type=%s", name, type(error).__name__)
                trace.append({"step": "gather", "tools": tools_used, "count": len(found), "result": "failed",
                              "reason": f"tool_error:{type(error).__name__}"})
                return gathered(toolbox, "daily_note", round_no, seen, summary)
            tools_used.append(name)
            safe = [chunk for chunk in chunks if not suspicious_chunk(str(chunk.get("content", "")))]
            found.extend(safe)
            summary.append({"tool": name, "args": args, "count": len(safe),
                            "items": [{"title": chunk.get("title", ""),
                                       "head": mask_sensitive(" ".join(str(chunk.get("content", "")).split()))[:100],
                                       **({"photo_id": chunk["photo_id"], "tag": chunk.get("tag")}
                                          if "photo_id" in chunk else {})} for chunk in safe]})
        if not calls or answer.get("done") is True:
            break
    trace.append({"step": "gather", "tools": tools_used, "count": len(found)})
    return gathered(toolbox, "daily_note", round_no, seen, summary, mask_nested(found))


class FixtureToolbox:
    """가상 별빛반 시연 자료만 제공하는 도구함."""

    def __init__(self, child_name="가온", date="2026-12-07"):
        self.child_name, self.date = child_name, date

    def specs(self):
        return [
            {"name": "child_photos", "description": "그날 이 아이 사진 메타데이터",
             "args": {"date": "YYYY-MM-DD"}},
            {"name": "child_notes", "description": "승인된 아이 메모", "args": {}},
        ]

    def call(self, name, args):
        if name not in {"child_photos", "child_notes"}:
            raise ValueError("없는 도구예요")
        if not isinstance(args, dict) or set(args) - {"date"}:
            raise ValueError("date만 받을 수 있어요")
        if args.get("date", self.date) != self.date:
            raise ValueError("요청 날짜가 도구함 범위를 벗어났어요")
        if name == "child_photos":
            return [
                {"title": "블록으로 마을 만들기", "content": "블록으로 마을 만들기", "photo_id": "fixture-photo-1",
                 "tag": "confirmed", "source": {"type": "photo", "photo_id": "fixture-photo-1"}},
                {"title": "텃밭에 물 주기", "content": "텃밭에 물 주기", "photo_id": "fixture-photo-2",
                 "tag": "auto", "source": {"type": "photo", "photo_id": "fixture-photo-2"}},
            ]
        return [{"title": "승인된 아이 메모", "content": f"{self.child_name}가 블록 놀이에 참여함",
                 "source": {"type": "child_note", "id": "fixture-note-1"}}]
