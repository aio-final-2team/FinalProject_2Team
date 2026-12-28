"""하루 중 기록의 입력과 아이별 시간순 목록이에요."""

from datetime import date, datetime
from uuid import UUID

from pydantic import ConfigDict, Field

from app.api.schemas.base import BaseModel

from app.core.schedule import KST


class DailyRecordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID
    body: str = Field(min_length=1, max_length=500)
    note_date: date = Field(default_factory=lambda: datetime.now(KST).date())


class DailyRecordCreate(DailyRecordIn):
    once: bool = False  # true면 같은 선생님이 같은 날 같은 아이에게 남긴 같은 글이 있을 때 새로 만들지 않고 그 기록을 줘요


class DailyRecordOut(DailyRecordIn):
    validate_nonblank = False  # 지난 판의 공백 기록도 읽고 삭제할 수 있어요.
    model_config = ConfigDict(extra="ignore")
    id: UUID
    classroom_id: UUID
    author_id: UUID
    created_at: datetime


class DailyRecordsOut(BaseModel):
    items: list[DailyRecordOut]
