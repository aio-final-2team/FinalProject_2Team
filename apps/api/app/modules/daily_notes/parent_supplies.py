"""보호자에게 공개한 자료에서 가져갈 날의 준비물 원문 줄을 찾아요.

물은 날이 확정된 쉬는 날(주말·공휴일·확인한 휴원·방학)이면 먼저 그 사실을 알리고 다음 등원일의 준비물을 찾아요.
원이 아직 쉬는 날을 정하지 않았거나 엇갈린 일정이 걸려 있으면('확인 중') 단정하지 않아요.
"""

from agents.ask import About
from agents.llm import ModelError
from agents.supplies import lines_for
from app import backend
from app.core import parent_ask
from app.core.ai_runs import ai_run
from app.core.config import settings
from app.core.consents import require_complete
from app.core.errors import ApiError
from app.core.schedule import closed_on, next_school_day, school_day

_HOLIDAY_NAMES = {
    "01-01": "신정",
    "03-01": "삼일절",
    "05-05": "어린이날",
    "06-06": "현충일",
    "08-15": "광복절",
    "10-03": "개천절",
    "10-09": "한글날",
    "12-25": "성탄절",
}


def _closed_name(day, confirmed_events):
    title = next((e["title"] for e in confirmed_events if e["date"] <= day <= (e["end_date"] or e["date"])), None)
    return _HOLIDAY_NAMES.get(day.strftime("%m-%d")) or title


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


def find(user, child_id, day):
    child = next((c for c in backend.users.children_of(user.id) if c.id == child_id), None)
    if child is None:
        raise ApiError(404, "NOT_FOUND")
    require_complete(user)
    if not 0 <= (day - parent_ask.kst_today()).days <= 31:
        raise ApiError(422, "VALIDATION_FAILED")
    if settings.data_backend == "mock":
        events = backend.calendar.events(user.org_id, ("pending", "confirmed"))
        confirmed_events = [e for e in events if e["closed"] and e["status"] == "confirmed"]
        confirmed_spans = [(e["date"], e["end_date"]) for e in confirmed_events]
        checking_spans = [(e["date"], e["end_date"]) for e in events if e["closed"] and e["status"] == "pending"]
        _, extra = _calendar_plan(day, confirmed_events, confirmed_spans, checking_spans)
        return dict(date=day, items=[], **extra)
    from app.core.db import transaction
    from app.modules.daily_notes.supplies import build
    from app.modules.documents import ports as documents
    from app.modules.orchestration.interfaces import Scope

    with transaction() as conn:
        raw_confirmed = documents.closed_spans(conn, user.org_id)
        info = documents.closure_info(conn, user.org_id)
        disputed_set = set(info["disputed_confirmed_spans"])
        confirmed_spans = [span for span in raw_confirmed if span not in disputed_set]
        target, extra = _calendar_plan(day, info["confirmed_events"], confirmed_spans, info["checking_spans"])
        if target is None:
            return dict(date=day, items=[], **extra)
        scope = Scope(user.org_id, child.classroom_id, user.id, target, child_id=child_id, guardian_id=user.id)
        about = About(documents.other_child_names(conn, {"org_id": user.org_id, "child_id": None}))
        material = build(target, target, confirmed_spans, "", documents.note_materials(conn, user.org_id, scope, target))
    try:
        with ai_run("request", "writer", org_id=user.org_id, child_id=child_id, target_type="parent_supplies"):
            items = lines_for(material, about)
    except (ModelError, ValueError) as error:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
    return dict(date=day, items=[dict(document_title=item["document_title"], lines=item["lines"]) for item in items], **extra)
