"""로그인한 화면의 첫 조회 결과만 받는 내부 계측 경로."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core import access_log
from app.core.auth import CurrentUser, current_user

router = APIRouter(include_in_schema=False)


class Entry(BaseModel, extra="forbid", strict=True):
    platform: Literal["app", "web"]
    route_kind: list[Annotated[int, Field(ge=0, le=999)]] = Field(min_length=1, max_length=8)
    failed: bool
    overview: bool


@router.post("/telemetry/screens", status_code=204)
def screen_entry(body: Entry, user: CurrentUser = Depends(current_user)):
    kind = ".".join(map(str, body.route_kind))
    logging.getLogger(__name__).info("role=%s route_kind=%s platform=%s entries=1 failures=%d",
                                     user.role, kind, body.platform, body.failed)
    if user.role == "director" and body.overview:
        access_log.record_access(user=user, action="screen", resource_type="overview", resource_id=body.platform,
                                 result="failed" if body.failed else "ok")
