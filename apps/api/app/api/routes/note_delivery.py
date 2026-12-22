"""담당 교사에게 앱 안 알림의 발송 결과만 인원수로 보여 준다."""

from uuid import UUID

from fastapi import APIRouter, Depends

from app import backend
from app.api.schemas.base import BaseModel
from app.api.schemas.common import errors
from app.core.auth import CurrentUser, require_roles

router = APIRouter(prefix="/daily-notes/drafts/{input_id}/delivery", tags=["알림장·자료"])


class NoteDelivery(BaseModel):
    failed_count: int
    pending_count: int
    retryable_count: int


class NoteRetry(BaseModel):
    requeued_count: int


@router.get("", response_model=NoteDelivery, responses=errors(401, 403, 404, 422))
def note_delivery_status(input_id: UUID, user: CurrentUser = Depends(require_roles("teacher"))):
    return backend.note_delivery.status(user, input_id)


@router.post("/retry", response_model=NoteRetry, responses=errors(401, 403, 404, 422))
def retry_note_delivery(input_id: UUID, user: CurrentUser = Depends(require_roles("teacher"))):
    return backend.note_delivery.retry(user, input_id)
