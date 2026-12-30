"""알림장·기억 화면 계약."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import Field, model_validator
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page
from app.api.schemas.requests import RequestStatus
from app.api.schemas.actions import NoteLine
from app.api.schemas.card_views import JobError, RuleView


class DraftResponse(BaseModel):
    input_id: UUID
    draft_status: Literal["queued", "running", "succeeded", "failed"]
    error: JobError | None = None


class RegenerateResponse(DraftResponse):
    kept_edited: int = Field(ge=0)


class OpenCheck(BaseModel):
    id: str
    item_key: str
    kind: Literal["not_in_memo", "sensitive", "other_child", "date_check", "absent", "draft_failed", "check_failed", "request_missed", "return_limit"] = Field(
        description="화면에 띄울 행동 버튼 종류. 무엇이 문제인지는 problem이 말해요")
    problem: str = Field(description="무엇이 문제인지 한 줄. 화면 제목으로 그대로 보여요")
    action: str | None = Field(default=None, description="선생님이 할 일 한 줄(검사 AI나 코드가 써요, 없으면 null)")
    sentence: str | None = None
    request_id: UUID | None = None


class NoteLineOut(NoteLine):
    request_statuses: dict[str, RequestStatus] | None = None
    # 지난 판의 빈 줄도 읽어서 고칠 수 있어요. 쓰기는 NoteLine이 검사해요.
    validate_nonblank = False
    value: str
    request_status: RequestStatus | None = Field(default=None, description="투약·귀가 출처 요청의 현재 상태(읽기 전용)")


class NoteContentOut(BaseModel):
    items: list[NoteLineOut]


class NoteReplyAccepted(BaseModel):
    request_id: UUID


class NoteReply(NoteReplyAccepted):
    reply_done: bool = Field(default=False, description="서버가 판단한 알림장 답장 마무리 여부")
    body: str
    status: RequestStatus
    created_at: datetime

    @model_validator(mode="after")
    def default_reply_state(self):
        from app.core.request_rules import request_work

        if "reply_done" not in self.model_fields_set:
            self.reply_done = request_work(self.status)["reply_done"]
        return self


class SuppliesCheckOut(BaseModel):
    supplies_checked_at: datetime


class NotePhoto(BaseModel):
    photo_id: UUID
    file_url: str
    caption: str


class NoteView(BaseModel):
    id: UUID
    child_id: UUID
    note_date: date
    status: Literal["draft", "needs_check", "ready", "sent"]
    content: NoteContentOut
    open_checks: list[OpenCheck]
    confirmed_at: datetime | None
    sent_at: datetime | None
    version: int = Field(ge=1, description="내용 저장·정정 성공마다 1 증가해요")
    corrected_at: datetime | None
    supplies_checked_at: datetime | None = None
    replies: list[NoteReply] = Field(default_factory=list)
    photos: list[NotePhoto] = Field(default_factory=list)


class NoteListItem(NoteView):
    input_id: UUID


class NoteList(Page):
    items: list[NoteListItem]
    previous_note_dates: dict[UUID, date] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="기간 조회 때만 제공. 같은 열람 범위에서 기간 시작 전 마지막 알림장 날짜(아이별). 빈 객체면 더 없어요")
    missing_fields: dict[UUID, list[Literal["activity", "observation", "care", "photo"]]] = Field(
        default_factory=dict, exclude_if=lambda value: not value,
        description="A 마감의 아이별 빈 입력 코드(담임만). 안내이며 발송을 막지 않아요")
    pending_medication_count: int | None = Field(
        default=None, ge=0, description="그날 아직 완료하지 않은 투약 요청 수(교직원만). 알림장 발송은 막지 않아요")


class NoteResponse(BaseModel):
    note: NoteView


MemoryKind = Literal["rejection_reason", "preference", "tone", "care_note", "saved_answer", "rule"]


class MemoryView(BaseModel):
    id: int | UUID
    kind: MemoryKind
    reason_code: str | None
    content: str
    structured: dict
    created_at: datetime
    title: str
    title_generated: bool = False
    child_id: UUID | None = None
    child_name: str | None = None
    confirm_status: Literal["pending", "confirmed", "discarded"] = "confirmed"
    confirmed_at: datetime | None = None
    source: Literal["memory", "saved_answer", "rule"]


class SavedAnswerView(BaseModel):
    id: UUID
    question: str
    answer: str
    status: Literal["active", "off", "invalidated"]
    approved_at: datetime


class SavedAnswerResponse(BaseModel):
    saved_answer: SavedAnswerView


class MemoryConfirmation(BaseModel):
    id: int
    confirm_status: Literal["confirmed", "discarded"]
    confirmed_at: datetime | None


class ChildAllergiesResponse(BaseModel):
    child_id: UUID
    items: list[str]
    memory_id: int | None = None
    content: str | None = None


class MemoryList(Page):
    items: list[MemoryView]
    saved_answers: list[SavedAnswerView] = Field(default_factory=list)
    rules: list[RuleView] = Field(default_factory=list)


class SendResponse(BaseModel):
    sent_count: int
