"""안내문 문장별 대상 확인(장부 Y-430) 입출력. 새 주소만 쓰고 기존 자료 응답은 바꾸지 않는다."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from app.api.schemas.base import BaseModel


class AudienceTarget(BaseModel):
    """대상 하나: 원 전체 / 반 목록 / 만 나이."""
    kind: Literal["all", "classrooms", "age"]
    classroom_ids: list[UUID] | None = None
    ages: list[Annotated[int, Field(ge=3, le=5)]] | None = None


class AudienceRoom(BaseModel):
    id: UUID
    name: str
    age_group: int | None


class AudienceLine(BaseModel):
    text: str
    proposed: AudienceTarget | None
    reason: str | None
    confirmed: AudienceTarget | None
    confirmed_at: datetime | None


class AudienceChunk(BaseModel):
    chunk_index: int
    location: str | None
    content: str
    lines: list[AudienceLine]


class AudienceView(BaseModel):
    document_id: UUID
    classrooms: list[AudienceRoom]
    chunks: list[AudienceChunk]
    confirmed_count: int
    proposed_count: int
    reconfirm_needed: bool


class AudienceResponse(BaseModel):
    audience: AudienceView


class AudienceItemIn(BaseModel):
    chunk_index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=500)
    target: AudienceTarget | None = None


class AudienceIn(BaseModel):
    lines: list[AudienceItemIn] = Field(min_length=1, max_length=200)
