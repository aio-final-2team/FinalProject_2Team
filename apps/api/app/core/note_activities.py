"""알림장 활동 묶음의 공통 형식과 대표 사진 규칙이에요."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.errors import ApiError

ActivitySource = Literal["teacher_text", "daily_record", "photo", "teacher"]


class ActivityItem(BaseModel):
    title: str = Field(min_length=1, max_length=50, pattern=r"\S")
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")
    sources: list[ActivitySource]
    confirmed: bool
    cover_photo_id: UUID | None = None
    photo_ids: list[UUID] = Field(default_factory=list)


def activities_text(items):
    return "\n".join(f"{item.title}: {item.text}" for item in items)


def cover_photo_ids(items):
    if any(not item.confirmed for item in items):
        raise ApiError(422, "ACTIVITY_UNCONFIRMED", "확인 안 한 활동이 있어요. 확인하거나 빼 주세요.")
    ids = list(dict.fromkeys(item.cover_photo_id for item in items if item.cover_photo_id is not None))
    if len(ids) > 3:
        raise ApiError(422, "VALIDATION_FAILED", problem="대표 사진은 하루 최대 3장이에요.")
    return ids


def validate_covers(ids, photos, org_id, classroom_id, note_date):
    allowed = {p["id"] for p in photos if p["org_id"] == org_id and p["classroom_id"] == classroom_id
               and p["taken_on"] == note_date and p["status"] != "removed"}
    for photo_id in ids:
        if photo_id not in allowed:
            raise ApiError(422, "VALIDATION_FAILED", photo_id=photo_id,
                           problem="그 반·그 날짜의 삭제하지 않은 사진을 골라 주세요.")
