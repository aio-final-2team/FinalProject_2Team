"""56~58번 API: 담임의 하루 중 기록과 원장 읽기예요."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.daily_records import DailyRecordCreate, DailyRecordOut, DailyRecordsOut
from app.core.access_log import viewed
from app.core.auth import CurrentUser, require_roles

router = APIRouter(tags=["[제안] 하루 중 기록"])


@router.get("/classrooms/{classroom_id}/records", response_model=DailyRecordsOut,
            responses=errors(401, 403, 404, 422))
def list_records(classroom_id: UUID, note_date: date = Query(alias="date"),
                 days: int = Query(1, ge=1, le=31,
                     description="date를 마지막 날로 포함하는 기간(최대 31일). 생략하면 기존 하루 조회"),
                 child_id: UUID | None = Query(None, description="특정 아이의 기록만 조회"),
                 user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return viewed("daily_record", backend.daily_records.list_records(
        user, classroom_id, note_date, days=days, child_id=child_id))


@router.post("/classrooms/{classroom_id}/records", response_model=DailyRecordOut, status_code=201,
             responses=errors(401, 403, 404, 422))
def create_record(classroom_id: UUID, body: DailyRecordCreate,
                  user: CurrentUser = Depends(require_roles("teacher"))):
    return backend.daily_records.create(user, classroom_id, body)


@router.delete("/records/{record_id}", status_code=204, responses=errors(401, 403, 404, 422))
def delete_record(record_id: UUID, user: CurrentUser = Depends(require_roles("teacher"))):
    backend.daily_records.delete(user, record_id)
    return Response(status_code=204)
