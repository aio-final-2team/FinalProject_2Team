"""실행 API의 형식 검사. DB 상태는 저장소가 검사한다."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator, model_serializer, model_validator

from app.api.schemas.base import BaseModel, NulFreeString
from app.core.constants import MAX_DISPLAY_TITLE

from app.core.note_activities import ActivityItem, activities_text
from app.core.schedule import KST
from datetime import datetime

Reason = Literal["wrong_fact", "tone", "missing_info", "privacy", "policy",
                 "slot_unavailable", "room_unavailable", "other"]
RiskCategory = Literal["child_safety", "staff_attack", "legal_external", "privacy_leak"]
CardKind = Literal["reply_draft", "consult_slots", "director_report", "needs_info", "daily_note", "rule_proposal"]
InboxFilter = Literal["unassigned", "needs_review", "uncertain", "on_hold", "in_progress", "done"]


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class RequestMessageIn(MessageIn):
    all_days: bool = Field(default=False, description="여러 날로 접수한 투약·귀가면 아직 끝나지 않은 모든 날에 같은 글을 붙여요")


class NoteReplyIn(MessageIn):
    client_request_id: str | None = Field(default=None, min_length=8, max_length=64,
                                          description="같은 답장을 두 번 받지 않기 위한 키. 보내지 않으면 누를 때마다 새로 접수해요")


class SlotChoicesIn(BaseModel):
    slot_ids: list[int] | None = Field(default=None, min_length=1, max_length=3)
    none_fit: bool = False
    preferred_times: str | None = Field(default=None, min_length=1, max_length=200)
    ask_teacher: bool = Field(default=False, description="none_fit과 함께 true면 후보를 다시 찾지 않고 선생님께 여쭤봐요. preferred_times는 없어도 돼요")

    @model_validator(mode="after")
    def choices(self):
        if self.ask_teacher and not self.none_fit:
            raise ValueError("ask_teacher는 none_fit과 함께 보내요")
        if self.none_fit:
            if self.slot_ids is not None or not (self.preferred_times or "").strip() and (
                    self.preferred_times is not None or not self.ask_teacher):
                raise ValueError("preferred_times가 필요하고 slot_ids는 함께 보낼 수 없어요")
        elif not self.slot_ids or len(set(self.slot_ids)) != len(self.slot_ids):
            raise ValueError("서로 다른 slot_ids 1~3개가 필요해요")
        return self


class VersionIn(BaseModel):
    version: int = Field(ge=1)


class DecisionIn(VersionIn):
    decision: Literal["approve", "edit_approve", "reject", "hold", "resume", "dismiss", "complete", "escalate", "acknowledge"]
    reason_code: Reason | None = None
    reason_text: str | None = Field(default=None, min_length=1, max_length=500)
    hold_until: date | None = None
    edited_content: dict | None = None

    @field_validator("reason_text")
    @classmethod
    def meaningful_reason(cls, value):
        if value is not None and not value.strip():
            raise ValueError("이유를 적어 주세요")
        return value

    @model_validator(mode="after")
    def required_fields(self):
        if self.decision in ("reject", "dismiss") and self.reason_code is None:
            raise ValueError("reason_code가 필요해요")
        if self.reason_code == "other" and self.reason_text is None:
            raise ValueError("reason_text가 필요해요")
        if self.decision == "hold" and (self.reason_text is None or self.hold_until is None
                                       or self.hold_until <= datetime.now(KST).date()):
            raise ValueError("보류 이유와 오늘 이후의 hold_until이 필요해요")
        if self.decision == "edit_approve" and not self.edited_content:
            raise ValueError("edited_content가 필요해요")
        return self


class ReclassifyIn(VersionIn):
    risk_level: Literal["normal", "urgent"]
    risk_category: RiskCategory | None = None
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")

    @model_validator(mode="after")
    def category(self):
        if self.risk_level == "urgent" and self.risk_category is None:
            raise ValueError("긴급 사유 risk_category가 필요해요")
        return self


class BookingIn(VersionIn):
    slot_id: int = Field(ge=1)
    mode: Literal["in_person", "video"] | None = Field(
        default=None, description="확정할 방식. 생략하면 보호자가 고른 방식, 그것도 없으면 대면이에요")


class InstructionIn(VersionIn):
    instruction: str = Field(min_length=1, max_length=500, pattern=r"\S")


class ReassignIn(BaseModel):
    assignee_id: UUID
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


class RuleDecisionIn(BaseModel):
    decision: Literal["activate", "decline", "off"]


class MemoryConfirmIn(BaseModel):
    decision: Literal["remember", "discard"]


class ChildAllergiesIn(BaseModel):
    items: list[NulFreeString] = Field(..., max_length=12)
    clear_all: bool = False
    base_ids: list[int] | None = Field(default=None, description="편집 화면을 열 때 본 확인된 알레르기 기억 id 목록. 보내면 현재 목록과 다를 때 409예요")
    remove_note_ids: list[int] = Field(default_factory=list, description="보호자가 따로 지우겠다고 고른 기존 알레르기 메모 id 목록")

    @model_validator(mode="after")
    def require_clear_all_for_empty(self):
        if not self.items and not self.clear_all:
            raise ValueError("알레르기를 모두 지우려면 clear_all을 true로 보내 주세요")
        return self


class SavedAnswerStatusIn(BaseModel):
    status: Literal["off", "active"]


class NoteBatchIn(BaseModel):
    classroom_id: UUID
    note_date: date

    @field_validator("note_date")
    @classmethod
    def past_or_today(cls, value):
        if value > datetime.now(KST).date():
            raise ValueError("오늘 또는 지난 날짜만 쓸 수 있어요")
        return value


class ChildMemoIn(BaseModel):
    child_id: UUID
    memo: str = Field(min_length=1, max_length=500)


class NoteDraftIn(NoteBatchIn):
    activities: str | None = Field(default=None, min_length=1, max_length=2000)
    activity_items: list[ActivityItem] = Field(default_factory=list, max_length=6)
    supplies: str = Field(max_length=2000)
    child_memos: list[ChildMemoIn] = Field(default_factory=list)

    @model_validator(mode="after")
    def activity_content(self):
        if self.activity_items:
            self.activities = activities_text(self.activity_items)
        elif not self.activities or not self.activities.strip():
            raise ValueError("활동 글 또는 활동 묶음을 보내 주세요")
        return self

    @field_validator("child_memos")
    @classmethod
    def unique_children(cls, value):
        if len({memo.child_id for memo in value}) != len(value):
            raise ValueError("같은 아이의 메모는 한 번만 보내 주세요")
        return value


class NoteCloseIn(NoteBatchIn):
    model_config = {"extra": "forbid"}
    child_id: UUID | None = None


class NoteRevisionIn(NoteDraftIn):
    child_id: UUID | None = None


class NoteSource(BaseModel):
    type: Literal["teacher_input", "document", "request", "photo"]
    document_id: UUID | None = None
    document_title: str | None = None
    request_id: UUID | None = None
    photo_id: UUID | None = None
    request_ids: list[UUID] | None = None

    @model_validator(mode="after")
    def source_fields(self):
        if self.type == "document" and (self.document_id is None or not self.document_title):
            raise ValueError("문서 출처가 필요해요")
        if self.type == "request" and self.request_id is None:
            raise ValueError("request_id가 필요해요")
        if self.type == "photo" and self.photo_id is None:
            raise ValueError("photo_id가 필요해요")
        return self


class NoteLine(BaseModel):
    key: Literal["day", "meal", "medication", "pickup", "supplies", "child", "inquiry"]
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    source: NoteSource
    meal_photo_hidden: bool = Field(default=False, description="정정한 식단의 옛 참고 사진을 숨겨요")

    @model_serializer(mode="wrap")
    def stored_line(self, handler):
        row = handler(self)
        if not self.meal_photo_hidden:
            row.pop("meal_photo_hidden", None)
        return row

    @model_validator(mode="after")
    def child_source(self):
        if self.key == "child" and self.source.type not in ("teacher_input", "photo"):
            raise ValueError("아이 메모의 출처는 teacher_input 또는 photo예요")
        if self.key in ("inquiry", "medication", "pickup") and self.source.type != "request":
            raise ValueError("보호자 요청 줄의 출처는 request예요")
        return self


class NoteContent(BaseModel):
    items: list[NoteLine] = Field(min_length=1)


class NoteRevisionResponse(VersionIn):
    daily_note_id: UUID
    content: NoteContent


class NotePatchIn(BaseModel):
    version: int | None = Field(default=None, ge=1, description="조회한 note.version. 보내면 현재 판과 비교해요")
    content: NoteContent | None = None
    resolved_checks: list[str] = Field(default_factory=list)
    confirm: bool = False


class NoteCorrectIn(VersionIn):
    content: NoteContent
    reason_text: str = Field(min_length=1, max_length=500, pattern=r"\S")


class ConsultationDelayIn(BaseModel):
    expected_end_at: datetime


class ConsultationCancelIn(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
    reschedule: bool = False


DisplayTitle = Annotated[NulFreeString, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_DISPLAY_TITLE)]


class ConflictChoiceIn(BaseModel):
    choice: Literal["new", "old", "both"]


class DocumentPatchIn(BaseModel):
    display_title: DisplayTitle


class ReadingLineIn(BaseModel):
    text: Annotated[NulFreeString, StringConstraints(min_length=1, max_length=8000)] | None
