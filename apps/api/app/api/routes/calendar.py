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


@router.post("/calendar/events", status_code=201, response_model=CalendarItem, responses=errors(401, 403, 404, 409, 422))
def confirm_event(body: EventIn, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    """선생님·원장이 자료를 보고 일정을 확인해요. 같은 자료·날짜·이름이면 끝날·쉬는 날만 고쳐요.
    replaces를 보내면 그 일정을 새 값으로 한 번에 옮겨요. 이미 옮겼으면 같은 결과를, 그사이 바뀌었으면 409를 줘요."""
    return backend.calendar.confirm(user, body.model_dump())


@router.delete("/calendar/events/{event_id}", status_code=204, responses=errors(401, 403, 404, 409))
def remove_event(event_id: UUID, if_date: date | None = None, if_end_date: date | None = None, if_closed: bool = False,
                 user: CurrentUser = Depends(require_roles("teacher", "director"))):
    """if_date를 보내면 세 값이 지금과 같을 때만 지워요. 다르면 409와 지금 값을 줘요."""
    before = {"date": if_date, "end_date": if_end_date, "closed": if_closed} if if_date else None
    backend.calendar.remove(user, event_id, before)
    return Response(status_code=204)
