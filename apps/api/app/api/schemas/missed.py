"""못 본 글 개수·세 줄 요약과 일정이 겹치는 후보를 돌려줘요."""

from datetime import datetime
from typing import Literal
from uuid import UUID


from app.api.schemas.base import BaseModel

from app.api.schemas.calendar import CalendarItem


class MissedConflict(BaseModel):
    meetup_id: UUID
    title: str
    slot_id: UUID
    start_at: datetime
    end_at: datetime
    events: list[CalendarItem]


class MissedRead(BaseModel):
    read_at: datetime | None


class MissedOut(MissedRead):
    post_count: int
    summary: list[str]
    status: Literal["ok", "empty", "summary_failed"]
    conflicts: list[MissedConflict]
