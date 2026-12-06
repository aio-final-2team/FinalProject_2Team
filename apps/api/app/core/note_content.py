"""저장·확인·발송 모두 같은 알림장 본문 검사를 거쳐요."""
from pydantic import ValidationError

from app.api.schemas.actions import NoteContent
from app.core.errors import ApiError


def validate_content(content):
    try:
        NoteContent.model_validate(content)
    except ValidationError:
        raise ApiError(422, "VALIDATION_FAILED", field="content") from None
