"""원장용 교사 수정량 조회."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.common import errors
from app.core import users
from app.core.auth import CurrentUser, require_roles
from app.modules.audit.insights import Insights, edit_insights

router = APIRouter(prefix="/staff/insights", tags=["교직원 통계"])


@router.get("/edits", response_model=Insights, responses=errors(401, 403, 404, 422))
def edits(since: date | None = None, classroom_id: UUID | None = None,
          user: CurrentUser = Depends(require_roles("director"))):
    """since는 한국 시각 시작일(포함). org_reactions는 반 필터와 관계없이 원 전체의 반응이다."""
    if backend.users is not users:
        if classroom_id:
            backend.users.classroom_in_scope(user, classroom_id)
        return Insights(items=[], org_reactions={})
    return edit_insights(user, since, classroom_id)
