"""모의 API 저장소. 메모리 안에서만 살고, 서버를 다시 켜거나 reset()하면 데모 데이터로 돌아간다.

칸 이름은 DB 설계서(db_schema_draft.sql)의 컬럼 이름을 그대로 쓴다. T19부터 이 자리를 실제 DB 구현으로 바꾼다.
모의 AI는 요청을 받는 즉시 결과(분류·카드·상담 후보)를 만들어 두고, 스트림은 단계만 흉내 낸다.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.core import config
from app.core.errors import ApiError
from app.core.consents import require_complete
from app.core.constants import CARE_REQUEST_TYPES, OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.core.photos import profile_view
from app.core.schedule import KST, due_at
from app.mock.records import Approval, Booking, Notification, Document, Chunk, Evidence, Rule, NoteInput, Note


def now() -> datetime:
    return datetime.now(KST)


@dataclass
class User:
    id: UUID
    org_id: UUID
    role: str
    login_id: str
    password: str
    display_name: str
    token_version: int = 0
    is_active: bool = True
    account_id: UUID | None = None
    title: str | None = None


@dataclass
class Classroom:
    id: UUID
    org_id: UUID
    name: str
    dismissal_times: tuple[time, ...] = ()
    age_group: int | None = None
    school_year: int = 2026


@dataclass
class ClassroomStaff:
    classroom_id: UUID
    user_id: UUID
    valid_from: date | None = None
    valid_to: date | None = None
    is_homeroom: bool = True


@dataclass
class Child:
    id: UUID
    org_id: UUID
    classroom_id: UUID
    display_name: str
    guardian_ids: list[UUID]
    birth_date: date | None = None
    created_at: datetime = field(default_factory=lambda: now())

    @property
    def profile_photo(self):
        return profile_view(self.id, seed.profile_photo(self.id))


@dataclass
class Room:
    id: UUID
    org_id: UUID
    name: str


@dataclass
class Request:
    id: UUID
    org_id: UUID
    classroom_id: UUID
    child_id: UUID
    requester_id: UUID
    client_request_id: str
    type: str
    body: str
    title: str | None = None
    status: str = "received"
    urgency: str | None = None
    risk_level: str | None = None
    risk_category: str | None = None
    topic_key: str | None = None
    parent_confirmed_at: datetime | None = None
    missing_fields: list[str] = field(default_factory=list)
    care_detail: dict = field(default_factory=dict)
    assignee_id: UUID | None = None
    previous_request_id: UUID | None = None
    source_note_id: UUID | None = None
    created_at: datetime = field(default_factory=lambda: now())
    updated_at: datetime = field(default_factory=lambda: now())
    closed_at: datetime | None = None
    intent: str | None = None  # 감독 AI의 알림/부탁 분류(0022). 투약·귀가는 접수 때 'ask'
    started_design: str = field(default_factory=lambda: config.settings.agent_design)
    consult_mode: str | None = None  # 상담 신청 때 보호자가 고른 방식(0050)
    care_date: date | None = None  # 투약·귀가를 할 날(0067)


@dataclass
class Message:
    id: int
    request_id: UUID
    sender_type: str            # user · agent · system
    sender_id: UUID | None
    body: str
    created_at: datetime = field(default_factory=lambda: now())

    @property
    def sender_role(self) -> str | None:
        # DB 모드처럼 사람이 쓴 글만 쓴 사람의 역할을 붙여요.
        user = _state.users.get(self.sender_id) if self.sender_type == "user" else None
        return user.role if user else None


    def sender_label(self, viewer_id):
        user = _state.users.get(self.sender_id) if self.sender_type == "user" else None
        return ("나" if self.sender_id == viewer_id else user.display_name) if user else None


@dataclass
class Card:
    id: UUID
    org_id: UUID
    request_id: UUID | None
    kind: str                   # reply_draft · consult_slots · director_report · needs_info · daily_note · rule_proposal
    status: str = "pending"
    assignee_id: UUID | None = None
    due_at: datetime | None = None
    hold_until: date | None = None
    draft: dict[str, Any] = field(default_factory=dict)
    check_result: dict[str, Any] | None = None
    check_attempts: int = 0
    version: int = 1
    subject_type: str | None = None
    subject_id: UUID | None = None
    created_at: datetime = field(default_factory=lambda: now())
    updated_at: datetime = field(default_factory=lambda: now())
    closed_at: datetime | None = None


@dataclass
class Slot:
    id: int
    card_id: UUID
    org_id: UUID
    teacher_id: UUID
    room_id: UUID
    period: dict
    round: int = 1
    rank: int = 1
    status: str = "proposed"    # proposed · chosen_by_parent · confirmed · discarded
    chosen_at: datetime | None = None


@dataclass
class Event:
    id: int
    org_id: UUID
    action: str
    request_id: UUID | None = None
    card_id: UUID | None = None
    daily_note_id: UUID | None = None
    actor_type: str = "system"  # user · agent · system
    actor_id: UUID | None = None
    agent_name: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: now())


class _State:
    def __init__(self) -> None:
        self.accounts = {}
        self.phone_verifications = {}
        self.invites = {}
        self.join_requests = {}
        self.guardian_relations = {}
        self.membership_used_at = {}
        self.refresh_tokens = {}
        self.push_devices = {}
        org = seed.ORG
        self.organizations = {org: {"name": "가상 햇살유치원", "region": seed.NEIGHBORHOOD_REGION, "is_virtual": True},
                              seed.NEIGHBORHOOD_ORG: {"name": seed.NEIGHBORHOOD_NAME,
                                                     "region": seed.NEIGHBORHOOD_REGION, "is_virtual": True}}
        from app.core.onboarding import virtual_directory
        rows = virtual_directory()
        self.org_directory = {r["id"]: r for r in rows}
        for row in rows:
            if row["organization_id"] in self.organizations:
                self.organizations[row["organization_id"]]["directory_id"] = row["id"]
        self.users = {u["id"]: User(org_id=org, password=seed.DEMO_PASSWORD, **u) for u in seed.USERS}
        self.classrooms = {c["id"]: Classroom(org_id=org, dismissal_times=seed.DISMISSAL_TIMES, age_group=age, **c)
                           for c, age in zip(seed.CLASSROOMS, (4, 5), strict=True)}
        self.classroom_staff = [ClassroomStaff(**s) for s in seed.CLASSROOM_STAFF]
        self.children = {c["id"]: Child(org_id=org, **{**c, "guardian_ids": list(c["guardian_ids"])}) for c in seed.CHILDREN}
        self.rooms = {r["id"]: Room(org_id=org, **r) for r in seed.ROOMS}
        self.requests: dict[UUID, Request] = {}
        self.messages: list[Message] = []
        self.agent_reviews = {}
        self.cards: dict[UUID, Card] = {}
        self.slots: dict[int, Slot] = {}
        self.events: list[Event] = []
        self.approvals: list[Approval] = []
        self.bookings: dict[UUID, Booking] = {}
        self.consultation_notes = {}
        self.staff_busy_blocks: list[dict] = []
        self.notifications: dict[int, Notification] = {}
        self.documents: dict[UUID, Document] = {}
        self.document_classrooms: dict[UUID, list[UUID]] = {}
        self.org_events: dict[UUID, dict] = {}  # 선생님·원장이 확인한 원 일정
        self.chunks: dict[int, Chunk] = {}
        self.evidence: list[Evidence] = []
        self.rules: dict[UUID, Rule] = {}
        self.note_inputs: dict[UUID, NoteInput] = {}
        self.notes: dict[UUID, Note] = {}
        self.daily_records = {}
        self.feed_posts = {}
        self.feed_photos = {}
        self.class_meetups = {}
        self.meetup_rsvps = {}
        self.class_missed_reads = {}
        self.bus_routes = {seed.BUS_ROUTE: {"id": seed.BUS_ROUTE, "org_id": org, "name": "시연 버스(가상)",
                                          "stops": [dict(s) for s in seed.BUS_STOPS]}}
        self.bus_stop_children = dict(seed.BUS_ASSIGNMENTS)
        self.bus_runs, self.bus_positions, self.bus_alerts = {}, {}, set()
        self.class_photos = {}
        self.class_photo_faces = {}
        self.face_gallery = {}
        self.feed_likes = {}
        self.feed_comments = {}
        self.feed_comment_likes = {}
        self.growth_videos = {}
        self.memories = {}
        self.saved_answers = {}
        self.saved_answer_sources = {}
        self.consents = {}
        self.user_settings = {}
        self._seq = 1000

    def next_int(self) -> int:
        self._seq += 1
        return self._seq


_lock = threading.RLock()
_state = _State()


def reset() -> None:
    """데모 데이터로 되돌린다. 시험마다 부른다."""
    global _state
    with _lock:
        _state = _State()
        from app.mock.seeding import populate
        populate()


def state() -> _State:
    return _state


# ---------- 사람·범위 ----------

def get_user(user_id: UUID, connection=None) -> User | None:
    return _state.users.get(user_id)


def find_user_by_login(login_id: str) -> User | None:
    return next((u for u in _state.users.values() if u.login_id == login_id), None)


def authenticate(login_id: str, password: str) -> User | None:
    user = find_user_by_login(login_id)
    return user if user and user.is_active and user.password == password else None


def classroom_names(ids, connection=None) -> dict[UUID, str]:
    return {i: _state.classrooms[i].name for i in ids if i in _state.classrooms}


def children_of(parent_id: UUID, connection=None) -> list[Child]:
    return [c for c in _state.children.values() if parent_id in c.guardian_ids]


def classroom_ids_of(teacher_id: UUID, on: date | None = None, connection=None) -> list[UUID]:
    """오늘 볼 수 있는 반. 대체 담임은 valid_from~valid_to 안에서만(T04 7.1)."""
    on = on or now().date()
    out = []
    for s in _state.classroom_staff:
        if s.user_id != teacher_id:
            continue
        if (s.valid_from and on < s.valid_from) or (s.valid_to and on > s.valid_to):
            continue
        out.append(s.classroom_id)
    return out


def teachers_of(org_id: UUID, on: date | None = None, connection=None) -> list[dict]:
    """같은 기관의 활성 선생님과 오늘 맡은 반(70번 API). 연락처·로그인 ID는 넣지 않아요."""
    teachers = sorted((u for u in _state.users.values() if u.org_id == org_id and u.role == "teacher" and u.is_active),
                      key=lambda u: (u.display_name, u.id))
    return [{"id": u.id, "display_name": u.display_name,
             "classrooms": sorted(({"id": c, "name": _state.classrooms[c].name} for c in set(classroom_ids_of(u.id, on))),
                                  key=lambda c: (c["name"], c["id"]))}
            for u in teachers]


def classrooms_of(org_id: UUID, connection=None) -> list[dict]:
    """같은 기관의 모든 반. 맡은 선생님이 아직 없는 반도 들어 있어요."""
    return sorted(({"id": c.id, "name": c.name} for c in _state.classrooms.values() if c.org_id == org_id),
                  key=lambda c: (c["name"], c["id"]))


def homeroom_teacher(classroom_id: UUID) -> UUID | None:
    rows = sorted(_state.classroom_staff, key=lambda s: not s.is_homeroom)
    return next((s.user_id for s in rows if s.classroom_id == classroom_id
                 and (u := get_user(s.user_id)) and u.is_active and u.role == "teacher"
                 and classroom_id in classroom_ids_of(s.user_id)), None)


def director_of(org_id: UUID) -> UUID | None:
    return next((u.id for u in _state.users.values() if u.org_id == org_id and u.role == "director"), None)


def request_visible(user, req) -> bool:
    """지금 이 요청을 볼 수 있는지만 봐요(DB의 scope.request_visible과 같은 판정)."""
    if user.role == "parent":
        child = _state.children.get(req.child_id)
        return req.requester_id == user.id and (
            req.child_id is None or child is not None and user.id in child.guardian_ids)
    return user.role != "teacher" or req.classroom_id in classroom_ids_of(user.id) or any(
        c.request_id == req.id and c.assignee_id == user.id for c in _state.cards.values())


def child_visible(user, child) -> bool:
    """지금 이 아이를 볼 수 있는지만 봐요(DB의 scope.child_visible과 같은 판정)."""
    if user.role == "parent":
        return user.id in child.guardian_ids
    return user.role != "teacher" or child.classroom_id in classroom_ids_of(user.id)


def request_in_scope(user, request_id: UUID) -> Request:
    """범위 밖이면 있는지도 알리지 않고 404(API 설계 문서 4.2)."""
    req = _state.requests.get(request_id)
    if req is None or req.org_id != user.org_id:
        deny(user)
    if not request_visible(user, req):
        deny(user, req=req)
    expire(req.id)
    return req


# ---------- 이력 ----------

def add_event(req: Request | None, action: str, *, card: Card | None = None, actor_type: str = "system",
              actor_id: UUID | None = None, agent_name: str | None = None, from_status: str | None = None,
              to_status: str | None = None, daily_note_id: UUID | None = None, **detail) -> Event:
    ev = Event(id=_state.next_int(), org_id=(req.org_id if req else card.org_id if card else detail.pop("org_id")), action=action,
               request_id=req.id if req else None, card_id=card.id if card else None,
               actor_type=actor_type, actor_id=actor_id, agent_name=agent_name,
               from_status=from_status, to_status=to_status, detail=detail)
    ev.daily_note_id = daily_note_id
    from app.core.request_id import active_trace_id
    if ev.detail.get("trace_id") is None:
        ev.detail["trace_id"] = active_trace_id.get()
    _state.events.append(ev)
    if (action == "message_added" and req and req.started_design == "a"
            and req.type == "consultation" and req.status == "escalated"):
        from app.mock.agent_reviews import consultation_correction

        # message()의 잠금 안에서 이전 검토가 만료되는 동시에 새 입력 판을 처리한다.
        if correction := consultation_correction(req, ev):
            ev.from_status, ev.to_status = req.status, "received"
            req.status = ev.to_status
            proposal = _run_mock_ai(req, ev.detail["trace_id"], correction=correction)
            if proposal and proposal.assignee_id:
                from app.mock.notifications import create

                create(replace(ev, card_id=proposal.id), proposal.assignee_id, "parent_message")
            return ev
    from app.mock.notifications import notify_event
    notify_event(ev, req, card)
    return ev


def set_request_status(req: Request, to: str, **event_kw) -> None:
    frm, req.status, req.updated_at = req.status, to, now()
    if to in ("completed", "rejected"):
        req.closed_at = req.updated_at
    add_event(req, event_kw.pop("action", "classified"), from_status=frm, to_status=to, **event_kw)


# ---------- 요청 만들기 ----------

def create_request(user, *, client_request_id: str, type: str, body: str, child_id: UUID,
                   previous_request_id: UUID | None, trace_id: str | None,
                   pickup_guardian_id: UUID | None = None, source_note_id: UUID | None = None,
                   consult_mode: str | None = None, care_date: date | None = None,
                   days_from: UUID | None = None, med_index: int | None = None, **care_fields) -> tuple[Request, bool]:
    """(요청, 새로 만들었는지). 같은 client_request_id면 처음 요청을 돌려준다(6.4)."""
    with _lock:
        for r in _state.requests.values():
            if r.requester_id == user.id and r.client_request_id == client_request_id:
                require_complete(user)
                return r, False
        child = _state.children.get(child_id)
        if source_note_id is not None:
            from app.mock.notes import note_in_scope
            if note_in_scope(user, source_note_id).child_id != child_id:
                deny(user)
        if child is None or child.org_id != user.org_id or user.id not in child.guardian_ids:
            raise ApiError(404, "NOT_FOUND")
        from app.core.care import input_detail
        from app.core.constants import MEDICATION_FIELDS
        detail = input_detail(type, pickup_guardian_id=pickup_guardian_id, **care_fields)
        if type == "pickup" and pickup_guardian_id is not None:
            from app.mock.care import validate_guardian
            from app.core.pickup_notice import registered_detail
            detail = registered_detail(detail, validate_guardian(user, child_id, pickup_guardian_id))
        if previous_request_id is not None:
            prev = request_in_scope(user, previous_request_id)
            if prev.status not in ("completed", "rejected"):
                raise ApiError(409, "INVALID_TRANSITION")
        require_complete(user)
        req = Request(id=uuid4(), org_id=user.org_id, classroom_id=child.classroom_id, child_id=child.id,
                      requester_id=user.id, client_request_id=client_request_id, type=type, body=body,
                      title=body.split("\n")[0][:40], previous_request_id=previous_request_id, care_detail=detail,
                      consult_mode=consult_mode)
        req.source_note_id = source_note_id
        if type in CARE_REQUEST_TYPES:
            today = now().astimezone(KST).date()
            if care_date is not None and not 0 <= (care_date - today).days <= 31:
                raise ApiError(422, "VALIDATION_FAILED", field="care_date")
            detail["care_date_source"] = "screen" if care_date is not None else None
            req.care_date = care_date or today
            if days_from is not None:
                detail["days_from"] = str(days_from)
            if med_index is not None:
                from app.core.care import edited_title
                detail["care_checks"] = ["one_of_meds"]
                detail["med_index"], req.title = med_index, edited_title(type, detail, req.title)[:40]
        if type == "medication":
            req.missing_fields = [key for key in MEDICATION_FIELDS if not (detail.get(key) or "").strip()]
        _state.requests[req.id] = req
        _state.messages.append(Message(id=_state.next_int(), request_id=req.id, sender_type="user",
                                       sender_id=user.id, body=body))
        if type in CARE_REQUEST_TYPES:
            req.assignee_id, req.intent = homeroom_teacher(req.classroom_id), "ask"
        event = add_event(req, "created", actor_type="user", actor_id=user.id, to_status="received", trace_id=trace_id,
                  **({"fields": [k for k in detail if k not in ("care_date_source", "days_from", "med_index", "care_checks")]} if type in CARE_REQUEST_TYPES else {}))
        from app.mock.notes import request_received
        request_received(req, event)
        _run_mock_ai(req, trace_id)
        return req, True


# mock엔 감독 AI가 없어요. 빈 제안이면 실제 백엔드가 모델 없이 쓰는 낱말 대역과 같은 규칙으로 분류해요.
# 낱말 대역은 판단 필요를 만들지 않아서, 시연 시드의 판단 필요 사례만 정해 둔 감독 결과를 줘요.
# 시험은 이 함수를 가짜 감독 결과로 바꿔 끼워요(tests/fake_supervisor.py).
_DEMO_JUDGMENTS = {seed.demo_id("704"): {"risk_level": "uncertain", "risk_category": None,
                                         "risk_reason": "급식을 맡은 교직원을 탓하는 글인지 확신이 낮아요"}}


def _mock_proposal(req: Request) -> dict:
    return _DEMO_JUDGMENTS.get(req.id, {})


def _classify(req: Request, correction: list[Message] | None = None) -> dict:
    from app.modules.requests.supervisor import Dialogue, fee_to_director, validate_proposal

    source = replace(req, body=Dialogue([vars(m) for m in correction])) if correction else req
    proposal = _mock_proposal(source)
    if correction:
        # 지난 지목은 새 글로 대체하되 이전 대화의 긴급 신호까지 지우지는 않는다.
        latest = validate_proposal(req.type, correction[-1].body, proposal)
        proposal = {**proposal, "out_of_scope_kind": latest["out_of_scope_kind"]}
    if req.started_design == "a" and isinstance(proposal, dict) and proposal.get("items"):
        from agents.compare.holds import classification
        from agents.graphs.role_policy import WRITE_KINDS
        from app.mock import agent_reviews
        from app.modules.requests.requests import mixed_items

        fields, items = mixed_items(req.type, source.body, proposal)
        fields["mixed_urgent"] = fields["urgency"] == "urgent"
        for job, span, flags in items:
            if job == req.type and (fields["mixed_urgent"] or job not in CARE_REQUEST_TYPES):
                fields["out_of_scope_kind"] = flags["out_of_scope_kind"]
                continue
            stop = None if flags.get("by_hand") == "urgent" else classification(flags)
            if not stop and flags["intent"] == "notice":
                continue
            report = stop and stop.escalate
            owner = director_of(req.org_id) if report else homeroom_teacher(req.classroom_id)
            kind = "director_report" if report else WRITE_KINDS[job][0]
            key = agent_reviews.add(req.org_id, req.classroom_id, owner, kind, "human" if report else job,
                                    job, "request", req.id, {"summary": stop.reason if stop else "추가 업무를 확인해 주세요."},
                                    {stop.code: {"reason": stop.reason}} if stop and stop.hold else None)
            _state.agent_reviews[key]["evidence_span"] = span
    else:
        fields = validate_proposal(req.type, source.body, proposal)
        if req.started_design == "a":
            fields = fee_to_director(req.type, fields)
    for key in ("topic_key", "urgency", "risk_level", "risk_category", "intent"):
        setattr(req, key, fields.get(key))
    return fields


def _run_mock_ai(req: Request, trace_id: str | None, *, correction: list[Message] | None = None) -> Card | None:
    if req.type in CARE_REQUEST_TYPES and req.started_design != "a":
        return
    from app.core.request_rules import direct_notice_kind
    from app.modules.requests.complaints import REPEAT_REPORT_AT
    fields = _classify(req, correction)
    if fields.get("mixed_urgent"):
        from app.mock import agent_reviews
        agent_reviews.add(req.org_id, req.classroom_id, director_of(req.org_id), "director_report", "human",
                          req.type, "request", req.id, {"summary": "긴급"})
        set_request_status(req, "escalated", action="assigned", actor_type="agent", agent_name="supervisor")
        return
    if req.type in CARE_REQUEST_TYPES:
        return
    set_request_status(req, "classified", action="classified", actor_type="agent", agent_name="supervisor",
                       trace_id=trace_id)
    teacher = homeroom_teacher(req.classroom_id)
    req.assignee_id = teacher
    if correction:
        from agents.compare import holds
        from app.mock.agent_reviews import report_human

        stop = holds.classification(fields)
        if stop and stop.code == "H6":
            report_human(req, stop)
            set_request_status(req, "escalated", action="assigned", actor_type="agent",
                               agent_name="supervisor", trace_id=trace_id)
            return
    set_request_status(req, "assigned", action="assigned", actor_type="agent", agent_name="supervisor",
                       trace_id=trace_id)
    if req.started_design == "a":
        from agents.compare.holds import classification
        if fields.get("by_hand") == "fee":
            director = director_of(req.org_id)
            card = _new_card(req, "reply_draft", director,
                             {"text": "", "reason": "원비·환불 글이라 원장님이 직접 답해 주세요."})
            add_event(req, "drafted", card=card, actor_type="agent", agent_name="supervisor", trace_id=trace_id)
            if director:
                _state.messages.append(Message(id=_state.next_int(), request_id=req.id, sender_type="agent",
                                               sender_id=None, body="원비·환불 문의는 원장님이 직접 답해 드릴게요."))
                add_event(req, "checked", actor_type="agent", agent_name="supervisor", trace_id=trace_id,
                          scope_notice_kind="fee", message_id=_state.messages[-1].id)
            set_request_status(req, "awaiting_review", action="checked", card=card, actor_type="agent",
                               agent_name="supervisor", trace_id=trace_id)
            return card
        if fields.get("fee_report") and director_of(req.org_id):
            director = director_of(req.org_id)
            report = _new_card(req, "director_report", director,
                               {"summary": "원비·환불 문의가 함께 있어 원장님 확인이 필요해요."})
            add_event(req, "escalated", card=report, actor_type="agent", agent_name="supervisor", reason="fee_report")
            _state.messages.append(Message(id=_state.next_int(), request_id=req.id, sender_type="agent",
                                           sender_id=None, body="원비·환불 문의는 원장님께 전해 드렸어요."))
            add_event(req, "checked", actor_type="agent", agent_name="supervisor", trace_id=trace_id,
                      scope_notice_kind="fee", message_id=_state.messages[-1].id)
        stop = classification(fields)
        notice = fields["out_of_scope_kind"] if stop and stop.code == "H7" else None
        if notice:
            from agents.guardrails.refusal import compose
            from app.mock.agent_reviews import report_scope
            report_scope(req, notice)
            # 검토가 보호자 글의 판을 가리키도록 보고를 먼저 등록한다. mock은 외부 모델을 쓰지 않는다.
            _state.messages.append(Message(id=_state.next_int(), request_id=req.id, sender_type="agent",
                                           sender_id=None, body=compose(notice, enabled=False)))
            add_event(req, "checked", actor_type="agent", agent_name="supervisor", trace_id=trace_id,
                      scope_notice_kind=notice, message_id=_state.messages[-1].id)
            if notice == "other_teacher" and req.type == "consultation":
                _consultation_card(req, teacher)
            if req.type != "inquiry":
                set_request_status(req, "escalated", action="assigned", actor_type="agent",
                                   agent_name="supervisor", trace_id=trace_id)
                return
        if req.type == "inquiry" and (notice or (req.intent == "notice" and req.risk_level == "normal")):
            if not notice:
                from app.mock import agent_reviews

                agent_reviews.add(req.org_id, req.classroom_id, teacher, "reply_draft", "notice", "inquiry", "request",
                                  req.id, {"text": "보호자가 알려 주신 내용이에요. 답장 없이 확인만 하면 돼요."})
            set_request_status(req, "awaiting_review", action="checked", actor_type="agent",
                               agent_name="supervisor", trace_id=trace_id)
            return
    elif notice := direct_notice_kind(req.type, req.body, fields):
        _state.messages.append(Message(id=_state.next_int(), request_id=req.id, sender_type="agent",
                                       sender_id=None, body=OUT_OF_SCOPE_MESSAGES[notice]))
        if req.type == "inquiry":
            set_request_status(req, "sent_or_booked", action="out_of_scope_answered", kind=notice,
                               actor_type="agent", agent_name="supervisor", trace_id=trace_id)
            return
    summary = req.body[:60]
    high_risk = req.risk_level in ("urgent", "uncertain")
    reason = {"risk_reason": fields["risk_reason"]} if fields.get("risk_reason") else {}
    if req.type == "consultation":
        card = _consultation_card(req, teacher, reason)
        if teacher or not correction:
            _propose_slots(card, teacher, preferred_times=correction[-1].body if correction else None)
        set_request_status(req, "needs_info", action="info_requested", card=card, actor_type="agent",
                           agent_name="code", trace_id=trace_id)
        director = director_of(req.org_id)
        if high_risk and director:
            # DB 백엔드와 같이 상담 흐름은 두고 원장 보고 카드와 알림만 더해요.
            report = _new_card(req, "director_report", director, draft={"summary": summary, **reason})
            add_event(req, "escalated", card=report, actor_type="agent", agent_name="supervisor", trace_id=trace_id, reason="risk")
        return card if correction else None
    # 판단 필요도 초안을 써 두고(승인은 재분류 전까지 막혀요), 긴급만 초안 없이 넘겨요. DB 백엔드와 같아요.
    urgent = req.risk_level == "urgent"
    card = _new_card(req, "reply_draft", teacher, draft={
        "summary": summary, **reason,
        **({} if urgent else {"text": "(모의 초안) 말씀해 주셔서 감사합니다. 확인해서 다시 안내드릴게요."}),
    })
    if not urgent:
        from app.mock.documents import attach_evidence
        attach_evidence(card)
        card.check_result = {"passed": True, "issues": [], "attempt": 1}
    add_event(req, "drafted", card=card, actor_type="agent", agent_name="document", trace_id=trace_id)
    if high_risk or (req.type == "complaint" and (repeat_count(req) or 0) >= REPEAT_REPORT_AT):
        report = _new_card(req, "director_report", director_of(req.org_id), draft={"summary": summary, **reason})
        set_request_status(req, "escalated", action="escalated", card=report, actor_type="agent",
                           agent_name="supervisor", trace_id=trace_id, reason="risk" if high_risk else "repeat")
        return
    set_request_status(req, "awaiting_review", action="checked", card=card, actor_type="agent",
                       agent_name="checker", trace_id=trace_id)


def _consultation_card(req, teacher, draft=None):
    if req.started_design == "a" and not slots_of_request(req.id):
        card = next((c for c in cards_of(req.id) if c.kind == "consult_slots"
                     and c.status in ("pending", "unassigned") and not c.draft), None)
        if card:
            unassigned = card.assignee_id is not None and teacher is None
            card.assignee_id, card.status, card.draft = teacher, "pending" if teacher else "unassigned", draft or {}
            card.version += 1
            if unassigned:
                add_event(req, "created", card=card, actor_type="agent", agent_name="supervisor")
            return card
    return _new_card(req, "consult_slots", teacher, draft=draft)


def _new_card(req: Request, kind: str, assignee: UUID | None, draft: dict | None = None) -> Card:
    card = Card(id=uuid4(), org_id=req.org_id, request_id=req.id, kind=kind,
                status="pending" if assignee else "unassigned", assignee_id=assignee, draft=draft or {},
                due_at=due_at(req.created_at, req.type, req.risk_level, kind))
    _state.cards[card.id] = card
    add_event(req, "created", card=card, actor_type="agent", agent_name="supervisor")
    return card


def _next_weekday(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def slot_conflicts(org_id, teacher, room, period, mode=None):
    """담임은 방식과 관계없이, 상담실은 대면끼리만 겹쳐요."""
    start, end = period["start"], period["end"]
    return any(b["org_id"] == org_id and b["user_id"] == teacher
               and start < b["period"]["end"] and b["period"]["start"] < end
               for b in _state.staff_busy_blocks) or any(
        b.org_id == org_id and b.status == "confirmed"
        and (b.teacher_id == teacher or (b.room_id == room and mode != "video" and b.mode == "in_person"))
        and start < (b.expected_end_at or b.period["end"]) and b.period["start"] < end
        for b in _state.bookings.values())


def room_taken(org_id, request_id, room, period):
    """화상을 대면으로 바꾸기 전에 다른 대면 예약과 다른 보호자가 24시간 확보한 대면 후보를 봐요."""
    start, end = period["start"], period["end"]
    return any(b.org_id == org_id and b.request_id != request_id and b.status == "confirmed" and b.mode == "in_person"
               and b.room_id == room and start < (b.expected_end_at or b.period["end"]) and b.period["start"] < end
               for b in _state.bookings.values()) or any(
        s.org_id == org_id and s.room_id == room and s.status == "chosen_by_parent"
        and s.chosen_at > now()-timedelta(hours=24) and _state.cards[s.card_id].request_id != request_id
        and consult_mode(_state.cards[s.card_id]) != "video" and start < s.period["end"] and s.period["start"] < end
        for s in _state.slots.values())


def consult_mode(card: Card) -> str | None:
    req = _state.requests.get(card.request_id)
    return req.consult_mode if req else None


def _propose_slots(card: Card, teacher: UUID | None, round_no: int = 1, *, preferred_times=None, count=3) -> list[Slot]:
    """평일 15:00·16:00 중 확정·살아 있는 체크·켠 상담 시간 규칙과 맞지 않는 칸을 빼고 세 칸을 골라요."""
    from app.mock.memories import active_rules
    from app.core.constants import CONSULTATION_WINDOW_DAYS
    from app.modules.consultations.slots import fallback_preference, preference_key, preferred_or_memory, rule_bounds
    if preferred_times is None:
        preferred_times = next((e.detail["preferred_times"] for e in reversed(events_of(card.request_id))
                                if "preferred_times" in e.detail), None)
    if preferred_times is None and card.request_id in _state.requests:
        preferred_times = _state.requests[card.request_id].body  # 첫 후보는 요청 글의 희망을 읽어요(DB판과 같음)
    preference = fallback_preference(preferred_times, now())  # 모의엔 AI가 없어 정규식 대역만 써요.
    if _state.memories and card.request_id in _state.requests:
        from app.mock.memories import load_preferences
        req = _state.requests[card.request_id]
        preference = preferred_or_memory(preference, load_preferences(req.org_id, req.requester_id))
    first = _next_weekday(now().date())
    mode = consult_mode(card)
    room = next(iter(_state.rooms))
    teacher = teacher or seed.TEACHER
    rules = [rule["rule_json"] for rule in active_rules(card.org_id, teacher, ("slot_unavailable",))]
    candidates = []
    day = first
    while day <= now().date()+timedelta(days=CONSULTATION_WINDOW_DAYS):
        lower, upper = rule_bounds(rules, day, datetime.combine(day, time(), KST), datetime.combine(day, time.max, KST))
        for hour in (15, 16):
            start = datetime.combine(day, time(hour), KST)
            end = start + timedelta(minutes=30)

            def overlaps(period):
                return start < period["end"] and period["start"] < end

            if start < lower or end > upper or slot_conflicts(
                    card.org_id, teacher, room, {"start": start, "end": end}, mode):
                continue
            if any(s.org_id == card.org_id and overlaps(s.period) and (
                    _state.cards[s.card_id].request_id == card.request_id
                    or (s.status == "chosen_by_parent" and s.chosen_at > now()-timedelta(hours=24)
                        and (s.teacher_id == teacher or (s.room_id == room and mode != "video"
                             and consult_mode(_state.cards[s.card_id]) != "video")))) for s in _state.slots.values()):
                continue
            candidates.append({"start": start, "end": end})
        day = _next_weekday(day)
    out = []
    for rank, period in enumerate(sorted(candidates, key=preference_key(preference, now()))[:count], 1):
        slot = Slot(id=_state.next_int(), card_id=card.id, org_id=card.org_id, teacher_id=teacher,
                    room_id=room, period=period, round=round_no, rank=rank)
        _state.slots[slot.id] = slot
        out.append(slot)
    return out


# ---------- 조회 ----------

def get_request(request_id: UUID | None) -> Request | None:
    """이미 범위를 확인한 카드가 가리키는 요청. 요청 없는 카드면 None."""
    return _state.requests.get(request_id)


def requests_of(user, status=None) -> list[Request]:
    return [r for r in _state.requests.values() if r.org_id == user.org_id and request_visible(user, r)
            and (status is None or r.status == status)]


def room_name(room_id: UUID) -> str:
    return _state.rooms[room_id].name


def confirmed_booking_of(request_id: UUID) -> Booking | None:
    return next((b for b in _state.bookings.values() if b.request_id == request_id and b.status == "confirmed"), None)


def rejection_of(request_id: UUID) -> dict | None:
    return next(({"reason_code": a.reason_code, "reason_text": a.reason_text}
                 for a in reversed(_state.approvals) if a.decision == "dismiss"
                 and _state.cards[a.card_id].request_id == request_id), None)


def approved_cards_of(request_id: UUID) -> list[Card]:
    return [card for card in cards_of(request_id)
            if any(a.card_id == card.id and a.decision in ("approve", "edit_approve") for a in _state.approvals)]


def messages_of(request_id: UUID) -> list[Message]:
    return [m for m in _state.messages if m.request_id == request_id]


def events_of(request_id: UUID) -> list[Event]:
    return [e for e in _state.events if e.request_id == request_id]


def cards_of(request_id: UUID) -> list[Card]:
    return [c for c in _state.cards.values() if c.request_id == request_id]


def slots_of_request(request_id: UUID) -> list[Slot]:
    card_ids = {c.id for c in cards_of(request_id) if c.kind == "consult_slots"}
    return sorted((s for s in _state.slots.values() if s.card_id in card_ids), key=lambda s: (s.round, s.rank))


def hold_until_of(request_id: UUID) -> date | None:
    return next((c.hold_until for c in cards_of(request_id) if c.status == "on_hold"
                 and not (c.kind == "director_report" and _state.requests[request_id].type == "consultation")), None)


def repeat_count(req):
    if req.type != "complaint" or req.topic_key in (None, "other"):
        return None
    return sum(r.org_id == req.org_id and r.classroom_id == req.classroom_id and r.type == "complaint"
               and r.topic_key == req.topic_key and r.created_at >= now() - timedelta(days=30)
               for r in _state.requests.values())


def expire(request_id=None):
    """읽을 때 기한이 지난 보류와 상담 후보를 한 번만 되돌린다."""
    with _lock:
        for card in list(_state.cards.values()):
            if request_id is not None and card.request_id != request_id:
                continue
            req = _state.requests.get(card.request_id)
            if card.status == "on_hold" and card.hold_until <= now().date():
                card.status, card.hold_until = "pending", None
                card.version += 1
                card.updated_at = now()
                if req and card.kind == "director_report" and req.type == "consultation":
                    add_event(req, "resumed", card=card, automatic=True)
                elif req:
                    set_request_status(req, "awaiting_review", action="resumed", card=card, automatic=True)
            if req is None or req.status != "awaiting_review":
                continue
            expired = [s for s in _state.slots.values() if s.card_id == card.id
                       and s.status == "chosen_by_parent" and s.chosen_at + timedelta(hours=24) <= now()]
            for slot in expired:
                slot.status, slot.chosen_at = "proposed", None
            if expired:
                set_request_status(req, "needs_info", action="slot_hold_expired", card=card)


def deny(user, req=None, card=None):
    add_event(req, "permission_denied", card=card, org_id=user.org_id, actor_type="user", actor_id=user.id)
    raise ApiError(404, "NOT_FOUND")


def classroom_in_scope(user, classroom_id):
    classroom = _state.classrooms.get(classroom_id)
    if classroom is None or classroom.org_id != user.org_id or (user.role == "teacher"
            and classroom_id not in classroom_ids_of(user.id)):
        deny(user)
    return classroom


def classroom_children(user, classroom_id):
    classroom_in_scope(user, classroom_id)
    return [child for child in _state.children.values()
            if child.org_id == user.org_id and child.classroom_id == classroom_id]


reset()
