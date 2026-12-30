"""하루 중 기록의 입력과 아이별 시간순 목록이에요."""

from datetime import date, datetime
from typing import Literal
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


class QuickOption(BaseModel):
    key: str
    label: str
    source: Literal["common"] = "common"


# 반 기록 본문에서 예문을 뽑지 않아요. 아이를 특정하지 않는 공통 선택지만 재사용해요.
QUICK_OPTIONS = (
    QuickOption(key="lunch_all", label="점심 다 먹음"), QuickOption(key="lunch_half", label="점심 반 남김"),
    QuickOption(key="short_nap", label="낮잠 짧음"), QuickOption(key="help", label="친구 도와줌"),
    QuickOption(key="blocks", label="블록놀이 집중"), QuickOption(key="well", label="컨디션 좋음"),
)


class DailyRecordsOut(BaseModel):
    quick_options: list[QuickOption] = Field(default_factory=lambda: list(QUICK_OPTIONS))
    items: list[DailyRecordOut]
    previous_date: date | None = None
