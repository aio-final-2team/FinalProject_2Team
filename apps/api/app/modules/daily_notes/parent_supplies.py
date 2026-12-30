"""보호자에게 공개한 자료에서 가져갈 날의 준비물 원문 줄을 찾아요.

물은 날이 확정된 쉬는 날(주말·공휴일·확인한 휴원·방학)이면 먼저 그 사실을 알리고 다음 등원일의 준비물을 찾아요.
원이 아직 쉬는 날을 정하지 않았거나 엇갈린 일정이 걸려 있으면('확인 중') 단정하지 않아요.
"""

from datetime import timedelta
from functools import cache
import json

from agents.ask import About
from agents.llm import ModelError
from agents.supplies import lines_for
from app import backend
from app.core import calendar, parent_ask
from app.core.ai_runs import ai_run
from app.core.config import HOLIDAYS_FILE, settings
from app.core.consents import require_complete
from app.core.errors import ApiError
from app.core.schedule import closed_on, next_school_day, school_day

_FIXED_HOLIDAY_NAMES = {
    "01-01": "신정",
    "03-01": "삼일절",
    "05-05": "어린이날",
    "06-06": "현충일",
    "08-15": "광복절",
    "10-03": "개천절",
    "10-09": "한글날",
    "12-25": "성탄절",
}


@cache
def _holiday_names():
    try:
        return dict(json.loads(HOLIDAYS_FILE.read_text(encoding="utf-8")).get("days") or {})
    except OSError:
        return {}


def _closed_name(day, confirmed_events):
    title = next((e["title"] for e in confirmed_events if e["date"] <= day <= (e["end_date"] or e["date"])), None)
    return _holiday_names().get(day.isoformat()) or _FIXED_HOLIDAY_NAMES.get(day.strftime("%m-%d")) or title


def _calendar_plan(day, confirmed_events, confirmed_spans, checking_spans):
    if not school_day(day, confirmed_spans):
        name = _closed_name(day, confirmed_events)
        following = next_school_day(day, confirmed_spans)
        if closed_on(following, checking_spans):
            return None, dict(closed=True, closed_name=name, checking=True)
        return following, dict(closed=True, closed_name=name, next_school_day=following)
    if closed_on(day, checking_spans):
        return day, dict(checking=True)
    return day, {}


def _materials_as_of(day, target, today, confirmed_spans):
    """방학·휴원·연휴를 넘어 개학일(target) 준비물을 찾을 때는 방학 중 유효하던 안내문도 함께 읽어요.
    일반 등원일(직전 날도 등원일)은 기존대로 target 기준 유효 문서만 읽어요."""
    prev = target - timedelta(days=1)
    if target == day and school_day(prev, confirmed_spans):
        return target
    while not school_day(prev, confirmed_spans):
        prev -= timedelta(days=1)
    break_start = prev + timedelta(days=1)
    if today <= target and today >= break_start - timedelta(days=1):
        return min(break_start, today)
    return min(break_start, day)


def find(user, child_id, day):
    child = next((c for c in backend.users.children_of(user.id) if c.id == child_id), None)
    if child is None:
        raise ApiError(404, "NOT_FOUND")
    require_complete(user)
    today = parent_ask.kst_today()
    if not 0 <= (day - today).days <= 31:
        raise ApiError(422, "VALIDATION_FAILED")
    if settings.data_backend == "mock":
        events = backend.calendar.events(user.org_id, ("pending", "confirmed"))
        state = calendar.closure_state(events)
        _, extra = _calendar_plan(day, state["confirmed_events"], state["confirmed_spans"], state["checking_spans"])
        return dict(date=day, items=[], **extra)
    from app.core.db import transaction
    from app.modules.daily_notes.supplies import build
    from app.modules.documents import ports as documents
    from app.modules.orchestration.interfaces import Scope

    with transaction() as conn:
        info = documents.closure_info(conn, user.org_id)
        if "confirmed_spans" in info:
            confirmed_spans = info["confirmed_spans"]
        else:
            disputed_set = set(info.get("disputed_confirmed_spans", ()))
            confirmed_spans = [span for span in documents.closed_spans(conn, user.org_id) if span not in disputed_set]
        target, extra = _calendar_plan(day, info["confirmed_events"], confirmed_spans, info["checking_spans"])
        if target is None:
            return dict(date=day, items=[], **extra)
        valid_on = _materials_as_of(day, target, today, confirmed_spans)
        scope = Scope(user.org_id, child.classroom_id, user.id, valid_on, child_id=child_id, guardian_id=user.id)
        about = About(documents.other_child_names(conn, {"org_id": user.org_id, "child_id": None}))
        material = build(target, target, confirmed_spans, "", documents.note_materials(conn, user.org_id, scope, target))
    try:
        with ai_run("request", "writer", org_id=user.org_id, child_id=child_id, target_type="parent_supplies"):
            items = lines_for(material, about)
    except (ModelError, ValueError) as error:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
    return dict(date=day, items=[dict(document_title=item["document_title"], lines=item["lines"]) for item in items], **extra)
