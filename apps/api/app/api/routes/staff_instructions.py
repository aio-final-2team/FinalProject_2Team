"""자료 조회와 별개로 검토를 요청하는 교직원 창구."""
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.staff_instructions import PreparationMemo, StaffInstruction, StaffReceipt, SummaryDraft
from app.core import config, users
from app.core.auth import CurrentUser, require_roles
from app.core.consents import require_complete
from app.core.errors import ApiError
from app.core.features import optional_feature


def _enabled():
    if config.settings.agent_design != "a":
        raise ApiError(404, "NOT_FOUND")


router = APIRouter(tags=["교직원 검토"], dependencies=[Depends(_enabled)],
                   include_in_schema=config.settings.agent_design == "a")


def _service():
    if backend.users is users:
        from app.modules.orchestration import staff_instructions
    else:
        from app.mock import staff_instructions
    return staff_instructions


@router.post("/staff/instructions", response_model=StaffReceipt, responses=errors(401, 403, 404, 422, 503))
def submit(body: StaffInstruction, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    require_complete(user)
    if body.work_type == "consult_summary":
        optional_feature()
    return StaffReceipt(source_id=_service().submit(user, body))


@router.get("/staff/instructions/{source_id}/preparation", response_model=PreparationMemo,
            responses=errors(401, 403, 404, 422))
def preparation(source_id: UUID, find: bool = Query(default=True, description="false면 AI를 기다리지 않고 저장한 것만 줘요"),
                user: CurrentUser = Depends(require_roles("teacher"))):
    require_complete(user)
    return _service().memo(user, source_id, find)


@router.get("/staff/instructions/{source_id}/summary", response_model=SummaryDraft,
            responses=errors(401, 403, 404, 422), dependencies=[Depends(optional_feature)])
def summary(source_id: UUID, user: CurrentUser = Depends(require_roles("teacher"))):
    require_complete(user)
    return _service().summary(user, source_id)
