"""카드·현황·알림 화면 계약."""

from datetime import date, date as Date, datetime
from typing import Literal
from uuid import UUID
from pydantic import Field
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page, Period
from app.api.schemas.requests import CancellationOut, ConsultMode, MessageOut, RequestIntent, RequestStatus, RequestType, SourceOut, RequestView
from app.api.schemas.actions import CardKind
from app.api.schemas.request_views import INTENT_NOTE, RequestState


class CardState(BaseModel):
    id: UUID
    status: str
    version: int


class DecisionResponse(BaseModel):
    card: CardState
    request: RequestState | None = None
    next_card_id: UUID | None = None


class InstructionResponse(DecisionResponse):
    next_action: Literal["reassign"] | None = None
    message: str | None = None


class Person(BaseModel):
    id: UUID
    display_name: str
    role: Literal["teacher", "director"] | None = None


class ClassroomView(BaseModel):
    id: UUID
    name: str


class CheckSummary(BaseModel):
    passed: bool
    issue_count: int


class NoteBatchChild(BaseModel):
    child_id: UUID
    display_name: str
    note_id: UUID | None
    status: Literal["missing", "draft", "needs_check", "ready", "sent"]


class NoteBatchView(BaseModel):
    input_id: UUID
    draft_status: Literal["queued", "running", "succeeded", "failed"]
    children: list[NoteBatchChild]


class InboxSummary(BaseModel):
    waiting: int = 0
    delayed: int = 0
    unassigned: int = 0
    done_today: int = 0
    reports: int = 0
    teacher_now: int = 0
    teacher_waiting: int = 0
    teacher_done: int = 0


class CardItem(BaseModel):
    home_tab: Literal["ask", "send"] | None = None
    inbox_filter: str | None = None
    teacher_tab: str | None = None
    is_closed: bool = Field(default=False, description="서버가 판단한 카드 종료 여부")
    id: UUID
    kind: CardKind
    status: str
    status_label: str
    version: int
    request_id: UUID | None
    child_id: UUID | None
    child_name: str | None
    requester_name: str | None
    request_type: RequestType | None
    intent: RequestIntent | None = Field(default=None, description=INTENT_NOTE)
    title: str
    urgency: str | None
    risk_level: str | None
    risk_category: str | None
    is_urgent: bool
    repeat_count: int | None
    check: CheckSummary | None
    parent_choice_count: int | None
    classroom: ClassroomView | None
    assignee: Person | None
    due_at: datetime | None
    is_delayed: bool
    hold_until: date | None
    note_batch: NoteBatchView | None = None
    received_at: datetime | None = Field(default=None, description="이 글이 받은함에 들어온 시각(카드를 만든 때)")
    finished_at: datetime | None = Field(default=None, description="'끝남'에 들어간 시각. '끝남' 칸의 글만 채우고, 목록도 이 시각의 최근 순서예요")


class CardList(Page):
    summary: InboxSummary | None = None
    items: list[CardItem]
    counts: dict[str, int]
    type_counts: dict[str, int]


class CardView(CardState):
    is_closed: bool = Field(default=False, description="서버가 판단한 카드 종료 여부")
    kind: CardKind
    summary: str
    draft: dict
    check_result: dict | None
    check_attempts: int
    status_label: str | None = None
    note_batch: NoteBatchView | None = None
    assignee: Person | None = Field(default=None, description="지금 담당과 역할")
    my_turn: bool = Field(default=True, description="보는 사람이 처리할 차례인지. 교사는 지금 담당이거나 담당이 없는 글만 true, 원장은 늘 true")
    after_booking: bool = Field(default=False, description="상담 시간을 확정한 뒤 보호자가 이어 쓴 글의 카드인지. true면 답하거나 답장 없이 마무리하고, 원장은 지시를 남겨요. 예약과 요청 상태는 그대로예요")
    passed_over: bool = Field(default=False, description="보호자가 이어 써서 새 카드가 맡은 답장 카드인지. true면 이 카드로는 처리 완료를 못 해요")
    next_card_id: UUID | None = Field(default=None, description="물러난 카드의 남은 질문이나 새 글을 맡은 답장 카드. 아직 없거나 물러난 카드가 아니면 null")


class EvidenceView(SourceOut):
    quote: str
    is_current: bool
    source_kind: Literal["document", "director_instruction"] = Field(
        default="document", description="원 자료 인용인지, 선생님에게만 보이는 원장님 지시인지")
    chunk_id: int | None = Field(default=None, description="원 자료 조각 ID. 수정 발송 때 보호자에게 뺄 근거를 고를 때 써요")
    parent_visible: bool | None = Field(default=None, description="보호자에게 공개되는 자료인지")


class ParentChoice(BaseModel):
    slot_id: int
    period: Period
    room: str
    chosen_at: datetime
    hold_expires_at: datetime


class RuleView(BaseModel):
    id: UUID
    reason_code: str
    rule_text: str
    status: str


class InstructionView(BaseModel):
    text: str
    by: Person
    at: datetime


class StaffRequest(RequestView):
    child_id: UUID | None
    child_name: str | None
    requester_name: str | None
    body: str
    risk_level: str | None
    risk_category: str | None
    repeat_count: int | None
    classroom_id: UUID
    intent: RequestIntent | None = Field(default=None, description=INTENT_NOTE)


class EventView(BaseModel):
    id: int
    action: str
    request_id: UUID | None
    card_id: UUID | None
    agent_name: str | None
    actor_type: str
    actor_id: UUID | None
    from_status: str | None
    to_status: str | None
    detail: dict
    created_at: datetime


class ParentWish(BaseModel):
    text: str
    at: datetime


class PreviousRequest(BaseModel):
    id: UUID
    type: RequestType
    title: str
    body: str
    status: RequestStatus
    created_at: datetime
    cancellations: list[CancellationOut] = Field(default_factory=list)


class CardDetail(BaseModel):
    card: CardView
    request: StaffRequest | None
    messages: list[MessageOut]
    evidence: list[EvidenceView]
    warnings: list[str]
    parent_choices: list[ParentChoice]
    requested_mode: ConsultMode | None = Field(default=None, description="상담 신청 때 보호자가 고른 방식. 고르지 않았거나 상담이 아니면 null")
    cancellations: list[CancellationOut] = Field(
        default_factory=list, description="이 상담의 취소·시간 바꾸기 기록(원래 시간·이유·누가). 상담이 아니면 빈 목록")
    parent_wish: ParentWish | None = Field(
        default=None, description="보호자가 '맞는 시간이 없어요'로 마지막에 적은 희망 글. 없으면 null")
    previous_request: PreviousRequest | None = Field(
        default=None, description="보호자가 끝난 요청을 이어서 새로 보냈을 때 그 앞 요청(같은 반일 때만). 없으면 null")
    rule: RuleView | None
    escalation_note: InstructionView | None = Field(
        default=None, description="같은 업무에서 교직원이 원장에게 마지막으로 물은 말·작성자·시각. 보호자·AI에는 제공하지 않아요.")
    director_instruction: InstructionView | None = Field(
        description="같은 요청의 최신 원장 지시. 원장 보고 카드와 담임 카드 상세에 함께 제공해요.",
    )
    timeline: list[EventView]


class ReclassifyResponse(BaseModel):
    request: StaffRequest


class AssignmentView(BaseModel):
    assignee: Person
    version: int


class ReassignResponse(BaseModel):
    card: AssignmentView


class RuleState(BaseModel):
    id: UUID
    status: str


class RuleResponse(BaseModel):
    rule: RuleState


class Reassignment(BaseModel):
    card_id: UUID
    from_: UUID | None = Field(alias="from")
    to: UUID
    reason: str
    at: datetime


class EvalView(BaseModel):
    suite: str
    requested_model: str
    returned_model: str | None
    passed: int
    total: int
    started_at: datetime


class MenuTask(BaseModel):
    id: UUID
    title: str


class MenuQuestionTask(MenuTask):
    count: int


class MenuTasks(BaseModel):
    documents: list[MenuTask]
    missing: list[date]
    questions: list[MenuQuestionTask] = []


class DocumentTask(BaseModel):
    # 쉬는 날로 정할지 / 다르게 적힌 곳에서 맞는 쪽 고르기 / 날짜를 확인할 일정 / 읽지 못한 자료 다시 읽기
    kind: Literal["closed", "choose", "events", "retry"]
    id: UUID
    title: str
    what: str | None
    date: Date | None = None  # closed일 때만 채워요
    end_date: Date | None = None


class Overview(BaseModel):
    summary: InboxSummary | None = None
    menu_tasks: MenuTasks | None = None
    document_tasks: list[DocumentTask] = []
    unassigned: int
    waiting: int
    delayed: int
    done_today: int
    completed_unconfirmed: int
    reassignments: list[Reassignment]
    eval: list[EvalView]


class NotificationTarget(BaseModel):
    kind: Literal["unavailable", "request", "care", "card", "consultation", "daily_note", "class_meetup", "org_post", "join_requests"]
    id: UUID | None = None
    child_id: UUID | None = None
    classroom_id: UUID | None = None
    note_date: date | None = None


class NotificationView(BaseModel):
    target: NotificationTarget | None = None
    id: int
    kind: Literal["needs_info", "new_card", "urgent_complaint", "uncertain_complaint", "director_report",
                  "on_hold", "sent_or_booked", "parent_confirmed", "completed", "rejected", "note_sent", "note_corrected",
                  "slot_hold_expired", "hold_resumed", "consultation_ending", "consultation_delayed", "care_requested", "care_confirmed",
                  "care_rejected", "cancelled", "parent_message", "reassigned", "consultation_booked", "memory_candidate",
                  "class_meetup_fixed", "class_meetup_cancelled", "bus_arriving", "photo_face_candidate", "feed_comment", "org_post",
                  "join_requested", "consultation_cancelled", "class_photo_failed", "consultation_starting",
                  "class_photo_published", "join_approved", "care_handled", "care_undone"]
    title: str
    body: str | None
    request_id: UUID | None
    subject_type: str | None
    subject_id: UUID | None
    read_at: datetime | None
    deliver_after: datetime
    child_name: str | None = None
    request_type: RequestType | None = Field(default=None, description="요청에 매인 알림이면 그 요청 종류. 앱 안 목록에만 있어요")
    request_title: str | None = Field(default=None, description="요청에 매인 알림이면 보호자 글 첫 줄(요청 제목). 보호자가 투약·귀가 칸을 고쳤으면 고친 값이에요. 폰 푸시 글에는 넣지 않아요")
    photo_date: date | None = Field(default=None, exclude_if=lambda value: value is None,
                                    description="정리하지 못한 사진의 활동 날짜. class_photo_failed 목록에만 있어요")


class NotificationList(Page):
    items: list[NotificationView]


class NotificationResponse(BaseModel):
    notification: NotificationView


class JobError(BaseModel):
    code: str
    message: str
