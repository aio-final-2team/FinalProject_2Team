"""식단·문서·상담 취소 화면 계약."""

from datetime import date, date as Date, datetime
from typing import Literal
from uuid import UUID
from pydantic import Field
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page, Period
from app.api.schemas.card_views import JobError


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
