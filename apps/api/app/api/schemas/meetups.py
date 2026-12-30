"""모임 제목·장소와 원하는 날짜·시간대를 주고받아요."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.api.schemas.base import BaseModel


class MeetupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=100)
    place: str = Field(min_length=1, max_length=300)
    date_from: date
    date_to: date
    duration_minutes: int = Field(ge=30, le=180)
    preference: Literal["weekday_evening", "weekend_day"]

    @field_validator("title", "place")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("제목과 장소를 적어 주세요")
        return value.strip()

    @model_validator(mode="after")
    def dates(self):
        if not 0 <= (self.date_to - self.date_from).days < 14:
            raise ValueError("날짜 범위는 1일부터 14일까지예요")
        return self


class RSVPIn(BaseModel):
    attendance: Literal["yes", "no"]


class FixIn(BaseModel):
    slot_id: UUID


class MeetupSlot(BaseModel):
    id: UUID
    start_at: datetime
    end_at: datetime


class MeetupOut(BaseModel):
    id: UUID
    classroom_id: UUID
    organizer_id: UUID
    title: str
    place: str
    status: Literal["open", "fixed", "cancelled"]
    fixed_slot_id: UUID | None
    created_at: datetime
    slots: list[MeetupSlot]
    attendees: list[str]
    my_attendance: Literal["yes", "no"] | None = None
    attendance_count: int
    notice: str | None


class MeetupsOut(BaseModel):
    items: list[MeetupOut]
