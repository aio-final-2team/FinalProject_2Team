"""감독의 교직원 전용 검토함."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app import backend
from app.api.schemas.agent_reviews import ReviewDecision, ReviewKind, ReviewList, ReviewResult
from app.api.schemas.common import errors
from app.core import access_log, jobs, users
from app.core.auth import CurrentUser, require_roles

router = APIRouter(prefix="/staff/reviews", tags=["교직원 검토"])
staff = require_roles("teacher", "director")


def _reviews():
    # 인증에 쓰는 저장소와 같은 쪽만 선택한다.
    if backend.users is users:
        from app.modules.orchestration import review_actions as reviews
    else:
        from app.mock import agent_reviews as reviews
    return reviews


@router.get("", response_model=ReviewList, responses=errors(401, 403, 422))
def list_reviews(kind: ReviewKind | None = None, classroom_id: UUID | None = None,
                 page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
                 user: CurrentUser = Depends(staff)):
    return access_log.viewed("review", _reviews().listing(user, kind, classroom_id, page, size))


@router.post("/{id}/decisions", response_model=ReviewResult, responses=errors(401, 403, 404, 409, 422))
def decide_review(id: UUID, body: ReviewDecision, background_tasks: BackgroundTasks, user: CurrentUser = Depends(staff)):
    result = _reviews().decide(user, id, body)
    # 같은 결정을 다시 보낸 응답(dict)은 이미 넣은 작업이라 다시 넣지 않는다.
    if isinstance(result, ReviewResult) and result.followup_request_id and backend.users is users:
        # 후속 요청도 보호자 접수처럼 커밋 뒤 바로 배정 작업을 넣는다(주기 점검을 기다리지 않음).
        jobs.dispatch_if_a(result.followup_request_id, background_tasks)
    return result
