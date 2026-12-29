"""모델에 노출하는 도구와 업무별 검토 결과. 발송·공개·예약·확정은 사람 전용이다."""

from types import MappingProxyType
from typing import Literal, Mapping

from agents.graphs.work_types import ROUTES, Role, WorkType
from app.modules.documents.tools import allowed_doc_types

_CONTROL = ("write_card", "hold", "report_to_supervisor")
_READ = ("documents", "calendar", "child_records", "daily_notes", "care", "memories", "open_cards")
ROLE_TOOLS: Mapping[Role, tuple[str, ...]] = MappingProxyType({
    "photo": (*_CONTROL, "photo_results", "photo_status"),
    "note": (*_CONTROL, *_READ, "photo_status", "draft_daily_notes"),
    "schedule": (*_CONTROL, *_READ, "forecast", "event_check", "consult_slots", "consult_history",
                 "summarize_consultation"),
    "reply": (*_CONTROL, *_READ, "meals", "photo_activities", "forecast", "law_article", "draft_answer", "group_inquiries", "schedule_read"),
})
_ALL = frozenset().union(*ROLE_TOOLS.values())
FORBIDDEN_TOOLS = MappingProxyType({role: _ALL.difference(tools) for role, tools in ROLE_TOOLS.items()})

ReviewKind = Literal["needs_info", "daily_note", "consult_slots", "director_report", "consult_summary", "reply_draft"]
WRITE_KINDS: Mapping[WorkType, tuple[ReviewKind, ...]] = MappingProxyType({
    "photo": ("needs_info",),
    "daily_note": ("daily_note", "needs_info"),
    "medication": ("needs_info",),
    "pickup": ("needs_info",),
    "consultation": ("consult_slots", "needs_info"),
    "consult_prep": ("director_report",),
    "consult_summary": ("consult_summary",),
    "event_check": ("director_report",),
    "menu_read": (),
    "event_read": (),
    "doc_compare": (),
    "inquiry": ("reply_draft",),
    "complaint": ("reply_draft",),
    "correction": ("reply_draft",),
})

# 한 담당 안에서도 다른 업무의 전용 도구로 결과를 만들 수 없다.
_DEDICATED = {
    "draft_daily_notes": "daily_note", "summarize_consultation": "consult_summary",
    "event_check": "event_check", "consult_slots": "consultation",
}
_COMPLAINT_DENIED = {"child_records", "daily_notes", "care", "schedule_read", "forecast"}
_ARGUMENTS = {
    "write_card": ("kind", "payload"), "hold": ("reason",), "report_to_supervisor": ("reason", "needed"),
    "documents": ("doc_type", "query"), "calendar": ("date", "until"), "meals": ("date", "until"), "event_check": ("query",),
    "draft_daily_notes": ("supplies",), "law_article": ("key",),
    **{tool: ("date",) for tool in ("child_records", "daily_notes", "photo_activities", "care", "forecast", "consult_slots")},
}


def check_tool(role: Role, work_type: WorkType, name: str, args: dict, *, has_candidates: bool = False) -> None:
    """도구별 형식 검사 후 호출한다. has_candidates는 현재 항목의 서버 조회 결과다."""
    if ROUTES.get(work_type) != role or name not in ROLE_TOOLS.get(role, ()):
        raise PermissionError("허용되지 않은 담당 또는 도구")
    if _DEDICATED.get(name, work_type) != work_type:
        raise PermissionError("다른 업무의 전용 도구")
    if not isinstance(args, dict) or args.keys() - set(_ARGUMENTS.get(name, ())):
        raise ValueError("허용되지 않은 인자")
    if any(not isinstance(value, str) for key, value in args.items() if key != "payload"):
        raise ValueError("카드 내용 외에는 문자열만 허용")
    if name == "photo_activities" and work_type != "inquiry":
        raise PermissionError("보호자 문의에서만 사진 활동을 확인해요")
    if work_type == "complaint" and (name in _COMPLAINT_DENIED or (
            name == "documents" and args.get("doc_type") not in allowed_doc_types(work_type))):
        raise PermissionError("민원 조회 범위 밖")
    if name != "write_card":
        return
    kind, payload = args.get("kind"), args.get("payload")
    if kind not in WRITE_KINDS[work_type] or kind in ("daily_note", "consult_summary"):
        raise PermissionError("이 업무에서 직접 쓸 수 없는 카드")
    if kind == "consult_slots":
        if not has_candidates or payload != {}:
            raise ValueError("서버가 조회한 후보만 사용")
        return
    if not isinstance(payload, dict) or payload.keys() - {"text", "evidence_ids"}:
        raise ValueError("문안과 근거 ID만 허용")
    text, ids = payload.get("text"), payload.get("evidence_ids", [])
    if not isinstance(text, str) or not text.strip():
        raise ValueError("초안 문안 필요")
    if not isinstance(ids, list) or any(type(ref) not in (str, int) for ref in ids):
        raise ValueError("잘못된 근거 ID")
