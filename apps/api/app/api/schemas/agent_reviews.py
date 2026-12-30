"""교직원 검토 전용 계약. 업무별 최종 결정은 기존 화면에서 받는다."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from agents.graphs.role_policy import ReviewKind
from agents.graphs.work_types import WorkType
from app.api.schemas.actions import Reason
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page

ReviewAction = Literal["confirm", "recheck", "create_followup"]


class ReviewDecision(BaseModel, extra="forbid"):
    version: int = Field(strict=True, ge=1)
    action: ReviewAction
    reason_code: Reason | Literal["admin_referral"] | None = None
    reason_text: str | None = Field(default=None, min_length=1, max_length=500)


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


class ReviewPreparation(BaseModel):
    summaries: list[str] = Field(description="이전에 확정한 상담 요약")
    observations: list[str] = Field(description="요즘 관찰 기록")


class StaffReview(BaseModel):
    id: UUID
    version: int
    kind: ReviewKind
    reason: str
    hold_codes: list[str] = Field(default_factory=list, exclude_if=lambda codes: not codes)
    risk_level: str | None = Field(default=None, exclude_if=lambda level: level is None)
    can_resolve_in_inbox: bool = Field(
        default=False, exclude_if=lambda value: not value,
        description="받은함의 그 글에서 답장·위험 정하기로 끝낼 수 있으면 true. 같은 카드의 보류를 모두 봐요. 없으면 false예요")
    confirm_resolves: bool = Field(
        default=False, exclude_if=lambda value: not value,
        description="confirm을 누르면 이 검토가 끝나면 true. 없으면 false예요")
    target: ReviewTarget
    allowed_actions: list[ReviewAction]
    missing_fields: list[Literal["previous_record", "observation"]] = Field(
        default_factory=list, exclude_if=lambda value: not value,
        description="상담 준비의 빈 입력 코드(현재 예약 담임만). 원문은 포함하지 않아요")
    preparation: ReviewPreparation | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="상담 준비로 모은 자료(현재 예약 담임만). 다른 아이 이름과 번호는 가려요")
    child_name: str | None = None
    request_preview: str | None = Field(default=None, description="접수 글의 맡은 구간 첫 줄을 가린 뒤 40자로 자른 요지. 정정 초안은 가린 전문")
    request_text: str | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="접수 글의 맡은 구간을 가린 내용(40자 제한 없음). 알림 확인(notice)은 여러 줄까지 포함해요")
    reason_note: str | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="담당이 남긴 확인 이유. 내부 코드·보호자 글·답장 초안은 빼고 다른 아이 이름과 번호는 가려요")
    event_check: EventReview | None = Field(default=None, description="행사 점검 또는 정정 안내의 원 통신문과 충돌 정보")


class ReviewList(Page):
    items: list[StaffReview]
