"""63번 API: [제안] 자료에서 원 일정을 읽어요."""

from datetime import date

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app import backend
from app.api.schemas.calendar import CalendarItem, CalendarOut, EventIn
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, current_user, require_roles
from app.core.errors import ApiError

router = APIRouter(tags=["[제안] 원 일정"])


@router.get("/calendar", response_model=CalendarOut, responses=errors(401, 422))
def calendar(from_: date = Query(..., alias="from"), to: date = Query(...),
             user: CurrentUser = Depends(current_user)):
    if from_ > to:
        raise ApiError(422, "VALIDATION_FAILED")
    return backend.calendar.listing(user, from_, to)


@router.post("/calendar/events", status_code=201, response_model=CalendarItem, responses=errors(401, 403, 404, 422))
def confirm_event(body: EventIn, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    """선생님·원장이 자료를 보고 일정을 확인해요. 같은 자료·날짜·이름이면 끝날·쉬는 날만 고쳐요."""
    return backend.calendar.confirm(user, body.model_dump())


@router.delete("/calendar/events/{event_id}", status_code=204, responses=errors(401, 403, 404))
def remove_event(event_id: UUID, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    backend.calendar.remove(user, event_id)
    return Response(status_code=204)
