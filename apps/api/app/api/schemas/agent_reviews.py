"""교직원 검토 전용 계약. 업무별 최종 결정은 기존 화면에서 받는다."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from agents.graphs.role_policy import ReviewKind
from agents.graphs.work_types import WorkType
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page

ReviewAction = Literal["confirm", "recheck", "create_followup"]


class ReviewDecision(BaseModel, extra="forbid"):
    version: int = Field(strict=True, ge=1)
    action: ReviewAction


class ReviewResult(BaseModel):
    id: UUID
    version: int
    action: ReviewAction
    followup_request_id: UUID | None


class ReviewTarget(BaseModel):
    work_type: WorkType
    source_kind: str
    source_id: str
    card_id: UUID | None
    daily_note_id: UUID | None
    consultation_note_id: UUID | None


class EventReview(BaseModel):
    document_id: UUID | None
    document_title: str
    conflicts: list[dict]


class StaffReview(BaseModel):
    id: UUID
    version: int
    kind: ReviewKind
    reason: str
    target: ReviewTarget
    allowed_actions: list[ReviewAction]
    child_name: str | None = None
    request_preview: str | None = Field(default=None, description="접수 글의 맡은 구간 또는 정정 초안 첫 줄을 가린 뒤 40자로 자른 요지")
    event_check: EventReview | None = Field(default=None, description="행사 점검 또는 정정 안내의 원 통신문과 충돌 정보")


class ReviewList(Page):
    items: list[StaffReview]
