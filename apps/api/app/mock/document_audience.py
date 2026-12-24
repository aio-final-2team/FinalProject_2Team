"""모의 백엔드에는 문장별 대상 확인이 없다. DB 모드에서만 동작해서 미구현으로 답한다."""

from app.core.errors import ApiError


def _unavailable(*args, **kwargs):
    raise ApiError(501, "NOT_IMPLEMENTED")


view = suggest = confirm = _unavailable
