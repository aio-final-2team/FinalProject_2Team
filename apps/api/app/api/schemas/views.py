"""목록과 상세의 화면 계약."""

from datetime import date, date as Date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.api.schemas.base import BaseModel

from app.api.schemas.common import Page, Period
from app.api.schemas.requests import (CancellationOut, CarePickupCheck, ConsultMode, MessageOut, PickupMethod, RequestIntent, RequestStatus, RequestType, SourceOut, BookingOut,
                                      RequestView, PickupTime, CareCheck, CARE_CHECKS_NOTE, PickupNotice)
from app.api.schemas.actions import CardKind, NoteLine

INTENT_NOTE = "감독 AI의 알림/부탁 분류. 투약·귀가는 늘 ask, 분류가 없으면 null"


class RequestItem(BaseModel):
    resolution: Literal["cancelled", "rejected"] | None = Field(
        default=None, exclude_if=lambda value: value is None, description="현재 요청의 취소 또는 거절 결과")
    id: UUID
    type: RequestType
    title: str | None
    status: RequestStatus
    status_label: str
    updated_at: datetime
    next_action: str | None
    hold_until: date | None = None
    created_at: datetime | None = Field(default=None, description="보낸 때")
    consult_start: datetime | None = Field(default=None, description="확정했거나 끝난 상담의 시작 시각. 상담이 아니거나 아직 안 잡혔거나 취소했으면 null")
    child_id: UUID | None = Field(default=None, description="어느 아이의 요청인지")
    child_name: str | None = Field(default=None, description="그 아이 이름. 아이가 둘 이상인 가정에서 나눠 보여요")
    care_date: date | None = Field(default=None, description="투약·귀가를 할 날(KST). 다른 요청은 null")
    urgent: bool = Field(default=False, description="급한 글로 읽었는지. 보호자 화면은 답을 기다리지 말고 전화하라고 알려요")


class RequestList(Page):
    items: list[RequestItem]


class StaffRequestItem(RequestItem):
    classroom_id: UUID | None
    child_id: UUID | None
    child_name: str | None
    requester_name: str | None
    answered_by: Literal["agent", "staff"] | None
    intent: RequestIntent | None = Field(default=None, description=INTENT_NOTE)


class StaffRequestList(Page):
    items: list[StaffRequestItem]


class CareFieldEdit(BaseModel):
    at: datetime
    fields: list[str]


class CareLastWord(BaseModel):
    message_id: int
    body: str
    sent_at: datetime
    differs: bool | None = Field(description="칸에 적힌 대로 하면 이 글과 어긋나는지 AI가 읽은 값. 아직 못 읽었으면 null이고, 화면은 어긋난 것처럼 글을 먼저 보여 줘요")
    edited_after: list[str] = Field(description="이 글을 쓴 뒤에 보호자가 고친 칸 이름")


class StaffPickupCheck(CarePickupCheck):
    by: str | None = Field(default=None, description="직접 확인하거나 인계한 교직원 이름")


class CareRequestItem(RequestItem):
    sort_minute: int | None = Field(default=None, ge=0, lt=1440, description="정렬용 한국 시각. 자정부터 분, 미정이면 null")
    child_id: UUID
    child_name: str
    created_at: datetime = Field(description="보호자가 요청을 접수한 시각. 알림장에는 이 날짜(KST)의 요청만 들어가요")
    medication_time: str | None = None
    pickup_time: PickupTime | None = None
    completed_at: datetime | None = Field(default=None, description="완료 처리 시각(선생님이 완료를 누른 시각). 실제 인계 시각과 다를 수 있어요")
    actual_at: datetime | None = None
    actual_time: PickupTime | None = Field(default=None, description="선생님이 직접 적은 실제 투약 시각(HH:MM). 적지 않았으면 null")
    version: int
    pickup_recheck: bool = Field(default=False, description="확인 뒤 등록 연결이 바뀌어 직접 확인 방법을 다시 남겨야 해요")
    unregistered_pickup: bool
    missing_fields: list[str]
    result_line: str | None = None
    intent: RequestIntent | None = Field(default=None, description=INTENT_NOTE)
    care_date: date = Field(description="투약·귀가를 할 날(KST). 오늘 케어·알림장·AI 답은 이 날짜로 걸러요")
    date_unclear: bool = Field(default=False, description="분리된 부탁의 할 날을 아직 몰라요. care_date는 목록 분류 날짜이며, 확인·완료할 수 없어요")
    pickup_notice: PickupNotice | None = None
    care_checks: list[CareCheck] = Field(default_factory=list, description=CARE_CHECKS_NOTE)
    pickup_method: PickupMethod | None = None
    bus_unconfirmed: bool = False
    bus_assigned: bool | None = Field(default=None, description="통학버스 하원일 때 하원 버스 배정 여부")
    bus_route_name: str | None = Field(default=None, description="배정된 하원 통학버스 노선 이름")
    bus_stop_name: str | None = Field(default=None, description="배정된 하원 통학버스 정류장 이름")
    pickup_name: str | None = None
    pickup_relation: str | None = None
    medication_name: str | None = None
    medication_dose: str | None = None
    changed_fields: list[str] = Field(default_factory=list, description="보호자가 접수 뒤 고친 칸 이름(바뀐 표시용). 고친 적 없으면 빈 목록")
    field_edits: list[CareFieldEdit] = Field(default_factory=list, description="보호자가 칸을 고친 때와 고친 칸. 오래된 것부터")
    last_word: CareLastWord | None = Field(default=None, description="보호자가 접수 뒤 이어 쓴 마지막 글. 이어 쓴 글이 없으면 null")
    pickup_checks: list[StaffPickupCheck] = Field(default_factory=list, description="미등록 인계자 하원에서 교직원이 직접 확인한 기록(확인·인계 순서, 현재 판 기준)")


class CareRequestList(Page):
    items: list[CareRequestItem]


class MessageResponse(BaseModel):
    message: MessageOut


class RequestState(BaseModel):
    id: UUID
    status: RequestStatus
    parent_confirmed_at: datetime | None = None


class ConfirmResponse(BaseModel):
    request: RequestState


class SlotState(BaseModel):
    id: int
    status: str


class ChoicesResponse(ConfirmResponse):
    slots: list[SlotState]


class BookingResponse(ConfirmResponse):
    booking: BookingOut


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


class CardItem(BaseModel):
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
    items: list[CardItem]
    counts: dict[str, int]
    type_counts: dict[str, int]


class CardView(CardState):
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
    body: str
    status: RequestStatus
    created_at: datetime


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


class MemoryList(Page):
    items: list[MemoryView]
    saved_answers: list[SavedAnswerView] = Field(default_factory=list)
    rules: list[RuleView] = Field(default_factory=list)


class SendResponse(BaseModel):
    sent_count: int


class BookedDish(BaseModel):
    name: str
    marks: str
    numbers: list[int]


class MenuAlternative(BaseModel):
    id: UUID
    day: date | None
    meal: str
    dishes: list[BookedDish]
    legend: dict[str, str | None]
    title: str


class MenuRow(BaseModel):
    id: UUID
    day: date | None
    meal: str
    dishes: list[BookedDish]
    legend: dict[str, str | None]
    status: Literal["pending", "confirmed", "unread", "conflict", "empty"]
    evidence: dict
    confirmed_by: UUID | None
    confirmed_at: datetime | None


class AskedFood(BaseModel):
    day: str = Field(min_length=1, max_length=10)
    meal: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=100)
    answer: Literal["yes", "no", "unknown"]


class AskedFoodView(AskedFood):
    absent: str | None  # 이름으로는 들어 있을 만한데 안 적힌 번호
    answer: Literal["yes", "no", "unknown"] | None


class MenuQuestion(BaseModel):
    item: str
    suggested: list[str]
    foods: list[AskedFoodView]


class MenuReview(BaseModel):
    state: Literal["reading", "empty", "ready"]
    rows: list[MenuRow]
    editable: bool
    alternatives: list[MenuAlternative] = []
    questions: list[MenuQuestion] | None = []


class MenuReviewResponse(BaseModel):
    menu_review: MenuReview | None


class EventReplaced(BaseModel):
    event_id: UUID
    date: Date
    end_date: Date | None
    closed: bool


class DocumentEventRow(BaseModel):
    id: UUID
    status: Literal["pending", "unread", "confirmed"]  # unread는 날짜를 사람이 확인하기 전에는 어디에도 안 써요
    title: str
    date: Date
    end_date: Date | None
    closed: bool
    kind: Literal["event", "period"]
    location: str | None
    quote: str
    reason: str | None  # 사람이 확인해야 하는 까닭이에요
    weekdays: list[str]  # 매주 하는 일이면 요일들이에요. date는 첫 회, last_date는 마지막 회예요
    last_date: Date | None
    conflict: bool  # 다른 자료와 다르게 적혀 있어요. conflicts에서 맞는 쪽을 골라요
    missing: bool  # 앞 판에서 확인했는데 새 판에 없는 일정이에요
    before: EventReplaced | None  # 앞 판에서 확인한 날이에요. 확인할 때 replaces로 그대로 보내요


class DocumentEventReview(BaseModel):
    unread_pages: list[int] = Field(default_factory=list)
    partial_pages: list[int] = Field(default_factory=list)
    state: Literal["reading", "failed", "empty", "ready"]
    rows: list[DocumentEventRow]


class MealDish(BookedDish):
    names: dict[str, str | None]
    uncertain: bool


class MealAllergy(BaseModel):
    item: str  # 보호자가 적은 주의 품목. 보호자에게는 자기 아이 것만, 교직원에게는 반 것을 누구 것인지 없이 줘요
    answer: Literal["yes", "unknown"]  # 들어간 음식 / 아직 확인하지 못한 음식
    foods: list[str]


class MealView(BaseModel):
    meal: str
    dishes: list[MealDish]
    allergy: list[MealAllergy] = []  # 오늘부터의 식단에만 있어요. 안 들어간 것이 확인된 음식은 없어요
    status: Literal["pending", "confirmed"] | None = None


class MealDay(BaseModel):
    date: date
    meals: list[MealView]
    missing: list[str]


class MealDays(BaseModel):
    items: list[MealDay]


class CheckingLine(BaseModel):
    index: int  # 조각 번호
    line: int
    value: str
    changed: bool = False  # 원에서 다른 자료가 맞다고 정해서 이 값은 이제 맞지 않아요


class ReadingLine(BaseModel):
    id: str
    page: int
    text: str
    has_box: bool


class ReadingReview(BaseModel):
    lines: list[ReadingLine]
    notes: list[str]


class ReadingReviewResponse(BaseModel):
    reading_review: ReadingReview | None


class DocumentWithdraw(BaseModel):
    allowed: bool
    events: int = Field(description="내리면 일부 반·공개 범위에서 사라지는 행사 수. 같은 행사·날짜로 세며 쉬는 날은 제외")
    closed_days: int = Field(description="내리면 일부 반·공개 범위에서 사라지는 쉬는 날짜 수")
    menu_days: int = Field(description="내리면 일부 반·공개 범위에서 사라지는 식단 날짜 수")


class DocumentView(BaseModel):
    withdraw: DocumentWithdraw | None = Field(default=None, description="잠금 없이 읽은 내리기 예상 수. 보호자는 계산하지 않고 null, 실행 때 다시 계산")
    reading_review: ReadingReview | None = None
    menu_review: MenuReview | None = None
    event_review: DocumentEventReview | None = None  # AI가 이 자료에서 옮긴 일정이에요. 학부모와 이 기능 전 자료는 null
    comparison: Literal["waiting", "failed", "done"] | None = None  # 다른 자료와 맞춰 보는 일. 이 기능 전 자료는 null
    checking: list[CheckingLine] = []  # 학부모에게만 채워요. 원에서 확인 중이거나 바뀐 이 자료의 줄이에요
    open_conflicts: int = 0
    id: UUID
    title: str
    display_title: str | None
    doc_type: str
    visibility: str
    classroom_ids: list[UUID]
    effective_from: date
    effective_to: date | None
    status: str
    ingest_status: Literal["queued", "running", "succeeded", "failed"]
    supersedes_id: UUID | None
    conflicts: list[dict]
    chunk_count: int
    error: JobError | None


class DocumentResponse(BaseModel):
    document: DocumentView


class DocumentChunk(BaseModel):
    index: int
    location: str | None
    content: str
    suspicious: bool


class DocumentDetailView(DocumentView):
    chunks: list[DocumentChunk]


class DocumentDetailResponse(BaseModel):
    document: DocumentDetailView


class DocumentList(Page):
    items: list[DocumentView]


class DelayedBooking(BaseModel):
    id: UUID
    period: Period
    status: Literal["confirmed"]
    expected_end_at: datetime


class CancelledBooking(BaseModel):
    id: UUID
    status: Literal["cancelled"]


class CancelledRequest(BaseModel):
    id: UUID
    status: Literal["rejected", "needs_info"]
    status_label: str


class ConsultationCancelResponse(BaseModel):
    booking: CancelledBooking
    request: CancelledRequest


class ConsultationDelayResponse(BaseModel):
    booking: DelayedBooking
    affected_bookings: int = Field(ge=0)


class MenuCorrection(BaseModel):
    id: UUID | None = None
    day: date
    meal: Literal["아침", "오전 간식", "점심", "오후 간식", "저녁"]
    when: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=100)
    foods: list[tuple[str, str]] = Field(min_length=1, max_length=40)


class MenuAnswer(BaseModel):
    item: str = Field(min_length=1, max_length=100)
    foods: list[AskedFood] = Field(min_length=1, max_length=2000)


class MenuAnswers(BaseModel):
    answers: list[MenuAnswer] = Field(min_length=1, max_length=200)


class MenuConfirmation(BaseModel):
    version: list[UUID] = Field(min_length=1, max_length=320)
    rows: list[MenuCorrection] = Field(max_length=310)
    legend: list[tuple[int, str]] = Field(max_length=99)
    no_menu: bool = False
    replace: list[UUID] = Field(default_factory=list, max_length=400)
