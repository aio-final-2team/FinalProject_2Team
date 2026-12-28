"""가상 상담 기록은 담임이 고쳐 확정하는 비공개 초안이에요."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.api.schemas.base import BaseModel


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: str = Field(min_length=1, max_length=1000)
    who: str = Field(min_length=1, max_length=200)
    when: str = Field(min_length=1, max_length=200)


class SensitiveMention(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["health", "family", "other"]
    sentence: str = Field(min_length=1, max_length=1000)


class ConsultationContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=5000)
    parent_concerns: list[str] = Field(max_length=20)
    agreed_actions: list[Action] = Field(max_length=20)
    sensitive_mentions: list[SensitiveMention] = Field(max_length=20)
    follow_up_date: date | None


class ConsultationNoteEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: ConsultationContent
    confirm: bool = False


class RecordingStatusIn(BaseModel):
    recording: bool = Field(description="녹음을 시작했으면 true, 멈췄으면 false")


class RecordingStatusOut(BaseModel):
    recording_started_at: datetime | None = Field(description="녹음 중이면 처음 켠 시각, 아니면 null")


class ConsultationNoteOut(BaseModel):
    id: UUID
    booking_id: UUID
    status: Literal["pending", "processing", "draft", "confirmed", "failed"]
    ai_original: dict | None
    content: ConsultationContent | None
    failure_reason: str | None
    failure_message: str | None = Field(default=None, exclude_if=lambda value: value is None,
                                        description="담임에게 보여 줄 안내. 예외 이름과 내부 사유는 포함하지 않아요")
    created_by: UUID
    created_at: datetime
    confirmed_by: UUID | None
    confirmed_at: datetime | None
