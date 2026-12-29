"""A 감독과 표 주인의 계약. 쓰기는 호출자가 연 같은 트랜잭션에서 처리한다."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.engine import Connection

from agents.graphs.role_policy import WRITE_KINDS, ReviewKind
from agents.graphs.work_types import ROUTES, WorkType
from app.api.schemas.requests import RequestType


@dataclass(frozen=True)
class Scope:
    org_id: UUID
    classroom_id: UUID
    actor_id: UUID
    today: date
    teacher_id: UUID | None = None
    child_id: UUID | None = None
    guardian_id: UUID | None = None


@dataclass(frozen=True)
class Incident:
    org_id: UUID
    incident_id: UUID
    source_kind: str
    source_id: UUID | int
    input_version: int
    request_type: RequestType | None
    scope: Scope
    trace_id: str

    def __post_init__(self):
        if self.org_id != self.scope.org_id:
            raise ValueError("사건과 범위의 원이 달라요")


@dataclass(frozen=True)
class WorkItem:
    seq: int
    work_type: WorkType
    evidence_span: tuple[int, int] | None = None  # 원문 문자 위치 [시작, 끝). 시스템 사건은 생략
    claim: "Claim | None" = field(default=None, compare=False, repr=False)  # 서버 실행 정보, 항목의 식별자는 그대로

    def __post_init__(self):
        if self.work_type not in ROUTES:
            raise ValueError("알 수 없는 업무")
        if self.evidence_span is not None:
            start, end = self.evidence_span
            if not 0 <= start < end:
                raise ValueError("잘못된 근거 위치")


class HoldCode(StrEnum):
    DATE_CONFLICT = "H1"
    TOOL_FAILURE = "H2"
    ANSWER_GAP = "H3"
    PHOTO_CONSENT = "H4"
    EMPTY_CLOSE = "H5"
    RISK = "H6"
    OUT_OF_SCOPE = "H7"
    HUMAN_ONLY = "H8"


@dataclass(frozen=True)
class Hold:
    code: HoldCode
    reason: str
    evidence: tuple[UUID | int | str, ...] = ()


@dataclass(frozen=True)
class Report:
    reason: str
    needed: WorkType | Literal["human"] = "human"


@dataclass(frozen=True)
class CardDraft:
    kind: ReviewKind
    purpose: str  # 서버가 지정
    payload: dict
    child_id: UUID | None = None
    daily_note_id: UUID | None = None
    consultation_note_id: UUID | None = None


@dataclass(frozen=True)
class RoleResult:
    item: WorkItem
    cards: tuple[CardDraft, ...] = ()
    holds: tuple[Hold, ...] = ()
    reports: tuple[Report, ...] = ()
    needs_info: tuple[str, ...] = ()
    audit: dict = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self):
        allowed = WRITE_KINDS[self.item.work_type]
        if any(card.kind not in allowed for card in self.cards) or (self.needs_info and "needs_info" not in allowed):
            raise ValueError("업무 밖의 검토 결과")


@dataclass(frozen=True)
class Claim:
    dispatch_id: UUID
    attempt: int  # 재선점 뒤 이전 실행의 결과를 거부한다.


class DispatchStore(Protocol):
    """03 orchestration/store. started_design은 A 배정 행이 하나라도 있으면 a."""

    def summarize(self, conn: Connection, org_id: UUID, incident: Incident) -> None: ...
    def started_design(self, conn: Connection, source_kind: str, source_id: UUID | int) -> Literal["a", "legacy"]: ...
    def get_dispatch(self, conn: Connection, org_id: UUID, dispatch_id: UUID, *, lock: bool = False) -> dict: ...
    def enqueue(self, conn: Connection, org_id: UUID, incident: Incident) -> UUID: ...
    def claim(self, conn: Connection, org_id: UUID, dispatch_id: UUID, lease_until: datetime) -> Claim | None: ...
    def recover_expired(self, conn: Connection, org_id: UUID, now: datetime) -> list[UUID]: ...
    def register_items(self, conn: Connection, org_id: UUID, claim: Claim, items: tuple[WorkItem, ...]) -> list[UUID]: ...
    def complete(self, conn: Connection, org_id: UUID, claim: Claim, result: RoleResult) -> None: ...
    def add_hold(self, conn: Connection, org_id: UUID, dispatch_id: UUID, hold: Hold) -> UUID: ...
    def release_hold(self, conn: Connection, org_id: UUID, hold_id: UUID, released_by: UUID, *, reason: str = "manual") -> None: ...
    def is_ask(self, conn: Connection, org_id: UUID, dispatch_id: UUID, *, still_open: bool = False) -> bool: ...
    def link_followup(self, conn: Connection, org_id: UUID, dispatch_id: UUID, request_id: UUID) -> None: ...
    def list_items(self, conn: Connection, org_id: UUID, incident_id: UUID, input_version: int) -> list[dict]: ...


class RequestPorts(Protocol):
    """08 requests/ports, requests/commands."""

    def get_request(self, conn: Connection, org_id: UUID, request_id: UUID, *, lock: bool = False) -> dict: ...
    def messages(self, conn: Connection, org_id: UUID, request_id: UUID) -> list[dict]: ...
    def care(self, conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]: ...
    def group_inquiries(self, conn: Connection, org_id: UUID, scope: Scope) -> list[dict]: ...
    def create_request(self, conn: Connection, org_id: UUID, requester_id: UUID, data: dict) -> UUID: ...
    def append_message(self, conn: Connection, org_id: UUID, request_id: UUID, sender_id: UUID, body: str) -> int: ...
    def save_classification(self, conn: Connection, org_id: UUID, request_id: UUID, fields: dict) -> None: ...
    def update_care(self, conn: Connection, org_id: UUID, request_id: UUID, version: int, changes: dict) -> None: ...
    def create_followup(self, conn: Connection, org_id: UUID, dispatch_id: UUID, confirmed_by: UUID) -> UUID: ...


class CardPorts(Protocol):
    """09 cards/ports, cards/commands, cards/reviews."""

    def get_card(self, conn: Connection, org_id: UUID, card_id: UUID, *, lock: bool = False) -> dict: ...
    def open_cards(self, conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType) -> list[dict]: ...
    def save_card(self, conn: Connection, org_id: UUID, dispatch_id: UUID, draft: CardDraft) -> UUID: ...
    def update_card(self, conn: Connection, org_id: UUID, card_id: UUID, version: int, changes: dict) -> None: ...
    def replace_evidence(self, conn: Connection, org_id: UUID, card_id: UUID, evidence: list[dict]) -> None: ...
    def save_review(self, conn: Connection, org_id: UUID, dispatch_id: UUID, draft: CardDraft,
                    *, card_id: UUID | None = None) -> UUID: ...
    def reviews(self, conn: Connection, org_id: UUID, dispatch_id: UUID) -> list[dict]: ...
    def save_approval(self, conn: Connection, org_id: UUID, card_id: UUID, version: int, actor_id: UUID,
                      decision: dict) -> None: ...


class PhotoPorts(Protocol):
    """11 photos/ports, photos/review."""

    def photo_status(self, conn: Connection, org_id: UUID, scope: Scope, day: date) -> dict: ...
    def child_photos(self, conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]: ...
    def photo_results(self, conn: Connection, org_id: UUID, scope: Scope, photo_ids: tuple[UUID, ...]) -> list[dict]: ...
    def save_analysis(self, conn: Connection, org_id: UUID, photo_id: UUID, score: float, faces: list[dict]) -> None: ...
    def review_photos(self, conn: Connection, org_id: UUID, incident: Incident, item: WorkItem) -> RoleResult: ...


class NotePorts(Protocol):
    """13·14 daily_notes/ports, daily_notes/care_service, daily_notes/review."""

    def child_records(self, conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]: ...
    def daily_notes(self, conn: Connection, org_id: UUID, scope: Scope, day: date) -> list[dict]: ...
    def prepare_care(self, org_id: UUID, incident: Incident, item: WorkItem) -> object: ...
    def review_care(self, conn: Connection, org_id: UUID, incident: Incident, item: WorkItem, prepared: object = None) -> RoleResult: ...
    def care_changed(self, conn: Connection, org_id: UUID, request_id: UUID, change: str) -> None: ...
    def draft_daily_notes(self, incident: Incident, item: WorkItem, supplies: str = "") -> RoleResult: ...
    def save_note(self, conn: Connection, org_id: UUID, input_id: UUID, run_token: str, draft: CardDraft) -> UUID: ...


class SchedulePorts(Protocol):
    """15·16 consultations/ports, consultations/commands, consultations/preparation, consultations/event_checks."""

    def consult_slots(self, conn: Connection, org_id: UUID, scope: Scope, day: date, request_id: UUID,
                      wish: dict | None = None) -> list[dict]: ...
    def read_wish(self, org_id: UUID, scope: Scope, day: date, request_id: UUID, wanted: str | None = None,
                  fallback: dict | None = None) -> dict | None: ...
    def consult_history(self, conn: Connection, org_id: UUID, scope: Scope) -> list[dict]: ...
    def save_slots(self, conn: Connection, org_id: UUID, card_id: UUID, slots: list[dict]) -> list[int]: ...
    def choose_slots(self, conn: Connection, org_id: UUID, card_id: UUID, slot_ids: list[int], actor_id: UUID) -> None: ...
    def expire_slots(self, conn: Connection, org_id: UUID, card_id: UUID) -> None: ...
    def book_slot(self, conn: Connection, org_id: UUID, request_id: UUID, slot_id: int, confirmed_by: UUID,
                  mode: str = "in_person") -> UUID: ...
    def consult_prep(self, incident: Incident, item: WorkItem) -> RoleResult: ...
    def summarize_consultation(self, incident: Incident, item: WorkItem) -> RoleResult: ...
    def save_summary(self, conn: Connection, org_id: UUID, booking_id: UUID, draft: dict) -> UUID: ...
    def event_check(self, conn: Connection, org_id: UUID, dispatch_id: UUID, event_key: str, facts: list[dict],
                    conflicts: list[dict], source_version: int) -> UUID: ...
    def schedule_read(self, conn: Connection, org_id: UUID, incident: Incident, event_key: str) -> dict: ...


class ReplyPorts(Protocol):
    """17·19 documents/ports, documents/reply_service."""

    def documents(self, conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType,
                  doc_type: str, query: str) -> list[dict]: ...
    def event_lines(self, conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, query: str) -> list[dict]: ...
    def calendar(self, conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, first: date, last: date) -> list[dict]: ...
    def meals(self, conn: Connection, org_id: UUID, scope: Scope, work_type: WorkType, first: date, last: date) -> list[dict]: ...
    def forecast(self, scope: Scope, day: date) -> dict | None: ...
    def law_article(self, scope: Scope, key: str) -> dict | None: ...
    def save_public_source(self, conn: Connection, org_id: UUID, source: dict) -> int: ...
    def draft_answer(self, incident: Incident, item: WorkItem, sources: list[dict]) -> RoleResult: ...


# 기존 함수는 소유 모듈에서 그대로 사용한다. 그래프에서 직접 import하지 않는다.
EXISTING_FUNCTIONS = {
    "app.core.scope": ("classroom_in_scope", "child_in_scope", "request_in_scope", "card_in_scope",
                       "note_input_in_scope", "note_in_scope"),
    "app.core.users": ("get_user", "classroom_ids_of", "children_of", "teachers_of"),
    "app.modules.requests.events": ("record", "set_status"),
    "app.modules.notifications.notifications": ("enqueue", "notify_event"),
    "app.modules.notifications.delivery": ("deliver_pending",),
    "app.modules.memories.memories": ("load_tones", "load_preferences", "active_rules",
                                      "after_request", "after_approval"),
    "app.modules.memories.saved_answers": ("find_saved_answer", "remember_answer"),
}


def final_check(incident: Incident, results: tuple[RoleResult, ...]) -> tuple[RoleResult, ...]:
    return results


@dataclass(frozen=True)
class OwnerPorts:
    transaction: Callable[[], AbstractContextManager[Connection]]
    store: DispatchStore
    requests: RequestPorts
    cards: CardPorts
    photos: PhotoPorts
    notes: NotePorts
    schedule: SchedulePorts
    reply: ReplyPorts
    load_tones: Callable[[Connection, UUID, UUID], list[dict]]
    load_preferences: Callable[[Connection, UUID, UUID], list[dict]]
    find_saved_answer: Callable[[dict], dict | None]
    final_check: Callable[[Incident, tuple[RoleResult, ...]], tuple[RoleResult, ...]] = final_check
