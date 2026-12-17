"""자료 조회와 별개로 검토를 요청하는 교직원 창구."""
from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.common import errors
from app.api.schemas.staff_instructions import StaffInstruction, StaffReceipt
from app.core import config, users
from app.core.auth import CurrentUser, require_roles
from app.core.consents import require_complete
from app.core.errors import ApiError


def _enabled():
    if config.settings.agent_design != "a":
        raise ApiError(404, "NOT_FOUND")


router = APIRouter(tags=["교직원 검토"], dependencies=[Depends(_enabled)],
                   include_in_schema=config.settings.agent_design == "a")


@router.post("/staff/instructions", response_model=StaffReceipt, responses=errors(401, 403, 404, 422, 503))
def submit(body: StaffInstruction, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    require_complete(user)
    if backend.users is users:
        from app.modules.orchestration import staff_instructions
    else:
        from app.mock import staff_instructions
    return StaffReceipt(source_id=staff_instructions.submit(user, body))
