"""선택 기능 API의 공통 의존성."""

from app.core import config
from app.core.errors import ApiError


def optional_feature():
    if not config.settings.optional_features:
        raise ApiError(404, "NOT_FOUND")
