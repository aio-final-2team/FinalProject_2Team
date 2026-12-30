"""[제안] 학부모 '묻고 전하기': AI가 무엇을 언제 것으로 찾을지만 정하고, 내용은 화면이 기존 API로 보여 줘요."""

from datetime import date as Date
from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.parent_ask import ParentAskIn, ParentAskOut, SuppliesOut
from app.core import parent_ask
from app.core.ai_runs import ai_run
from app.core.auth import CurrentUser, require_roles
from app.core.calendar import days_around
from app.core.consents import complete
from app.core.errors import ApiError

router = APIRouter(tags=["[제안] 묻고 전하기"])


def org_names(org_id):
    """원 아이 이름 전부예요. 이 아이 이름도 고르는 데 필요 없어 가려요."""
    from app.core.config import settings

    if settings.data_backend == "mock":
        from app.mock import store
        return [c.display_name for c in store.state().children.values() if c.org_id == org_id]
    from app.core.db import transaction
    from app.modules.documents.answer import other_child_names
    with transaction() as connection:
        return other_child_names(connection, {"org_id": org_id, "child_id": None})


def _pending(cards):
    if not cards:
        return None
    sends = []
    for card in cards:
        days = [d.isoformat() for d in card.dates]
        row = {"type": card.type, "body": card.body, "date": days[0] if len(days) == 1 else None}
        if len(days) > 1:
            row["dates"] = days
        elif not days and card.type in ("medication", "pickup"):
            row["date_unclear"] = True
        care = {k: v for k, v in (card.care.model_dump(exclude_none=True) if card.care else {}).items() if v}
        if care:
            row["care"] = care
        if card.type == "medication" and len(card.meds) > 1:
            row["meds"] = [m.model_dump(exclude_none=True) for m in card.meds]
        sends.append(row)
    return {"text": "\n".join(c.body for c in cards if c.body), "sends": sends}


def _normalize_send(row):
    if not row:
        return row
    out = dict(row)
    dates = out.get("dates") or []
    if len(dates) == 1 and not out.get("date"):
        out["date"] = dates[0]
        out["dates"] = []
    if out.get("meds") and len(out["meds"]) <= 1:
        out.pop("meds", None)
    return out


@router.post("/parent/ask", response_model=ParentAskOut, response_model_by_alias=True, responses=errors(401, 403, 404, 422))
def parent_question(body: ParentAskIn, user: CurrentUser = Depends(require_roles("parent"))):
    if all(c.id != body.child_id for c in backend.users.children_of(user.id)):
        raise ApiError(404, "NOT_FOUND")
    if not complete(user):  # AI 처리 동의가 없으면 글을 국외 AI에 보내지 않고 지금 방식으로 답해요
        plan = parent_ask.rule_plan(body.text)
        return dict(plan, cards_changed=False) if body.open_cards else plan
    names, (events, closed) = org_names(user.org_id), days_around(user, parent_ask.kst_today())
    with ai_run("request", "supervisor", org_id=user.org_id, child_id=body.child_id, target_type="parent_ask"):
        result = parent_ask.plan(body.text, body.recent, body.opened_note_date, names=names,
                                 previous=[(s.from_, s.to) for s in body.previous_look], events=events, closed=closed,
                                 just_sent=body.just_sent and body.just_sent.model_dump(), chosen=body.chosen_type,
                                 multiple=True, pending=_pending(body.open_cards))
    if result.get("sends"):
        result["sends"] = [_normalize_send(row) for row in result["sends"]]
    if result.get("send"):
        result["send"] = _normalize_send(result["send"])
    if body.open_cards:
        result["cards_changed"] = bool(result.get("changed_cards"))
    return result


@router.get("/children/{child_id}/supplies", response_model=SuppliesOut, responses=errors(401, 403, 404, 422, 503))
def child_supplies(child_id: UUID, date: Date, user: CurrentUser = Depends(require_roles("parent"))):
    from app.modules.daily_notes.parent_supplies import find

    return find(user, child_id, date)
