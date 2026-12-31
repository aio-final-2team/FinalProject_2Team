"""학부모 요청(API 설계 문서 3.1·3.2·3.7)."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.api.schemas.base import BaseModel

from app.api.schemas.common import Period

RequestType = Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
RequestReadType = RequestType
RequestIntent = Literal["notice", "ask"]
ConsultMode = Literal["in_person", "video"]
PickupMethod = Literal["person", "bus"]
PickupCheck = Literal["guardian_call", "guardian_direct", "id_checked", "both"]
PickupTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="희망 귀가 시각(HH:MM, 24시간)")]
CARE_AT_ONCE = 60  # 한 번에 만드는 투약 요청 수(약 × 날)
CareCheck = Literal["date", "sibling", "other_child", "medications", "one_of_meds", "pickup_method", "pickup_person"]
CARE_CHECKS_NOTE = ("선생님이 확인할 것. date=날짜를 못 정했거나 여러 날이라 보낸 날에 뒀어요, "
                    "sibling=형제 요청 글에서 함께 적혀 이 아이 칸에도 만들었어요, other_child=다른 집 아이 이름이 같이 적혔어요, "
                    "medications=글에 약이 둘 이상이라 약 칸을 믿지 말고 글을 봐야 해요, "
                    "one_of_meds=글에 적힌 다른 약은 따로 요청이 있어요, pickup_person=글과 고른 분을 확인해 주세요")
RequestStatus = Literal["received", "classified", "needs_info", "assigned", "awaiting_review", "approved",
                        "sent_or_booked", "completed", "on_hold", "escalated", "rejected"]


class MedicationFormat(BaseModel):
    @field_validator("medication_dose", "medication_time", check_fields=False)
    @classmethod
    def medication_format(cls, value, info):
        from app.core.medication_format import medication_problem
        if problem := medication_problem({info.field_name: value}):
            raise ValueError(problem[1])
        return value


class MedicationIn(MedicationFormat):
    """함께 부탁한 약 하나. 비운 칸은 담임이 다시 물어요"""
    model_config = {"extra": "forbid"}

    medication_name: str | None = Field(default=None, max_length=100)
    medication_dose: str | None = Field(default=None, max_length=100)
    medication_time: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def something(self):
        if not any((value or "").strip() for value in (self.medication_name, self.medication_dose, self.medication_time)):
            raise ValueError("약마다 이름이나 양, 먹일 때 가운데 하나는 적어요")
        return self


class RequestCreateIn(MedicationFormat):
    client_request_id: str = Field(min_length=8, max_length=64, description="같은 제출을 두 번 받지 않기 위한 키")
    type: RequestType
    body: str = Field(min_length=1, max_length=2000)
    child_id: UUID
    previous_request_id: UUID | None = Field(default=None, description="끝난 요청을 다시 열 때(T04 2.1)")
    pickup_guardian_id: UUID | None = Field(default=None, description="귀가 요청의 등록된 인계자. 미등록이면 생략해요")
    pickup_method: PickupMethod | None = Field(default=None, description="귀가 방법. person=직접 하원(기본), bus=통학버스 하원")
    pickup_name: str | None = Field(default=None, max_length=100)
    pickup_relation: str | None = Field(default=None, max_length=100)
    pickup_time: PickupTime | None = None
    medication_name: str | None = Field(default=None, max_length=100)
    medication_dose: str | None = Field(default=None, max_length=100)
    medication_time: str | None = Field(default=None, max_length=100)
    care_date: date | None = Field(default=None, description="투약·하원을 할 날. 화면에서 고른 날이에요. 생략하면 서버가 글에서 읽고, 없으면 보낸 날이에요")
    care_dates: list[date] = Field(default_factory=list, max_length=32, description="여러 날 부탁한 투약·하원의 할 날 모두. 날마다 요청이 하나씩 생기고, 응답은 첫날 요청이에요. care_date와 같이 보내지 않아요")
    medications: list[MedicationIn] = Field(default_factory=list, max_length=5, description="한 글에 부탁한 약이 둘 이상일 때 모두. 약마다 요청이 하나씩 생기고(여러 날이면 날마다), 응답은 첫날의 첫 약 요청이에요. medication_name 같은 약 하나의 칸과 같이 보내지 않아요")
    consult_mode: ConsultMode | None = Field(default=None, description="상담 요청에서 보호자가 고른 방식. 고르지 않으면 생략해요")

    @model_validator(mode="after")
    def pickup_guardian(self):
        if self.type != "pickup" and any(v is not None for v in (
                self.pickup_guardian_id, self.pickup_method, self.pickup_name, self.pickup_relation, self.pickup_time)):
            raise ValueError("인계자 정보는 귀가 요청에만 보내요")
        if self.pickup_method == "bus" and any(v is not None for v in (
                self.pickup_guardian_id, self.pickup_name, self.pickup_relation)):
            raise ValueError("통학버스 하원에는 데리러 오는 분을 함께 적지 않아요")
        if self.type != "medication" and any(v is not None for v in (
                self.medication_name, self.medication_dose, self.medication_time)):
            raise ValueError("투약 정보는 투약 요청에만 보내요")
        if self.type != "consultation" and self.consult_mode is not None:
            raise ValueError("상담 방식은 상담 요청에만 보내요")
        if self.type not in ("medication", "pickup") and (self.care_date is not None or self.care_dates):
            raise ValueError("날짜는 투약·귀가 요청에만 보내요")
        if self.care_date is not None and self.care_dates:
            raise ValueError("care_date와 care_dates 가운데 하나만 보내요")
        if self.medications and (self.type != "medication" or any(v is not None for v in (
                self.medication_name, self.medication_dose, self.medication_time))):
            raise ValueError("medications는 투약 요청에서 약 하나의 칸 대신 보내요")
        if len(self.medications) * max(len(set(self.care_dates)), 1) > CARE_AT_ONCE:
            raise ValueError(f"약과 날을 곱해 한 번에 {CARE_AT_ONCE}개까지 보내요")
        return self


class CareDecisionIn(BaseModel):
    decision: Literal["confirm", "complete", "reject", "undo"] = Field(
        description="undo=잘못 누른 완료를 되돌려 확인한 상태로 돌려요(이유 필수, 보호자에게도 보여요)")
    version: int = Field(ge=1, description="교직원이 본 care.version. 보호자 새 글·입력 수정마다 증가해요")
    pickup_guardian_id: UUID | None = None
    bus_check: bool = Field(default=False, description="교직원이 하원 방법과 버스 탑승·정류장을 직접 확인했어요")
    pickup_check: PickupCheck | None = Field(
        default=None,
        description="미등록 인계자 하원에서 교직원이 직접 확인한 방법. "
                    "guardian_call=보호자 전화 확인, guardian_direct=보호자 직접 확인, "
                    "id_checked=오신 분 신분 확인, both=보호자·신분 모두 확인")
    reason_text: str | None = Field(default=None, max_length=1000)
    actual_date: date | None = Field(default=None, description="실제 시각을 적을 때 교직원이 화면에서 확인한 투약 날짜")
    actual_time: PickupTime | None = Field(
        default=None,
        description="실제로 약을 먹인 시각(HH:MM, 24시간). 투약 완료할 때만 선택으로 보내요",
    )
    result_line: str | None = Field(default=None, max_length=200,
                                    description="완료 때 알림장에 남길 처리 결과 한 줄(선택). 비우면 시각 없는 기본 문장('투약 완료 처리했어요'·'귀가 요청을 완료 처리했어요')이 들어가요")

    @model_validator(mode="after")
    def rejection_reason(self):
        if self.decision == "reject" and not (self.reason_text or "").strip():
            raise ValueError("반려 사유를 적어 주세요")
        if self.decision == "undo" and not (self.reason_text or "").strip():
            raise ValueError("되돌리는 이유를 적어 주세요")
        if self.decision != "complete" and self.result_line is not None:
            raise ValueError("처리 결과는 완료할 때만 적어요")
        if self.bus_check and self.decision not in ("confirm", "complete"):
            raise ValueError("버스 확인은 확인·완료할 때만 보내요")
        if (self.actual_time is not None) != (self.actual_date is not None):
            raise ValueError("실제 먹인 시각은 화면에서 확인한 날짜와 함께 보내 주세요")
        if self.decision != "complete" and self.actual_time is not None:
            raise ValueError("실제 먹인 시각은 완료할 때만 보내요")
        if self.decision not in ("confirm", "complete") and self.pickup_check is not None:
            raise ValueError("미등록 인계자 확인 방법은 확인·완료할 때만 보내요")
        return self


class CareUpdateIn(MedicationFormat):
    model_config = {"extra": "forbid"}

    version: int = Field(ge=1, description="학부모가 본 care.version")
    pickup_guardian_id: UUID | None = None
    pickup_method: PickupMethod | None = None
    pickup_name: str | None = Field(default=None, max_length=100)
    pickup_relation: str | None = Field(default=None, max_length=100)
    pickup_time: PickupTime | None = None
    medication_name: str | None = Field(default=None, max_length=100)
    medication_dose: str | None = Field(default=None, max_length=100)
    medication_time: str | None = Field(default=None, max_length=100)
    care_date: date | None = Field(default=None, description="할 날. 오늘부터 31일 뒤까지이고 비울 수 없어요. 함께 접수한 다른 날과 같으면 422예요")

    @model_validator(mode="after")
    def changed_fields(self):
        if not self.model_fields_set - {"version"}:
            raise ValueError("고칠 칸을 보내 주세요")
        if "care_date" in self.model_fields_set and self.care_date is None:
            raise ValueError("할 날은 비울 수 없어요")
        if self.pickup_method == "bus" and any(
                v is not None and (not isinstance(v, str) or v.strip())
                for v in (self.pickup_guardian_id, self.pickup_name, self.pickup_relation)):
            raise ValueError("통학버스 하원에는 데리러 오는 분을 함께 적지 않아요")
        return self


class PickupGuardian(BaseModel):
    id: UUID
    display_name: str
    relation: Literal["mother", "father", "grandparent", "other"] = Field(description="아이와의 관계. 이름이 같은 인계자를 가를 때 써요")


class PickupGuardiansOut(BaseModel):
    items: list[PickupGuardian]
    outbound_bus_assigned: bool | None = Field(default=None, description="아이의 하원 통학버스 배정 여부")
    outbound_bus_stop_name: str | None = Field(default=None, description="배정된 하원 통학버스 정류장 이름")


class CareUndone(BaseModel):
    reason_text: str
    at: datetime
    actual_time: PickupTime | None = None
    actual_at: datetime | None = None


class CarePickupCheck(BaseModel):
    step: Literal["confirm", "complete"]
    method: PickupCheck | None = Field(default=None, description="직접 확인한 방법. 예전 화면에서 확인해 남지 않았으면 null")
    at: datetime


class PickupNotice(BaseModel):
    state: Literal["pending", "different", "unclear"]
    person: str | None = Field(default=None, description="AI가 읽은 실제 오는 분의 원문 인용. 없는 말을 쓰지 않아요")
    submitted_relation: str | None = Field(default=None, description="등록 관계로 정규화하기 전에 보낸 관계가 다르면 그 값")


class CareOut(BaseModel):
    version: int = Field(ge=1)
    pickup_guardian_id: UUID | None = None
    pickup_method: PickupMethod | None = None
    pickup_name: str | None = None
    pickup_relation: str | None = None
    pickup_time: PickupTime | None = None
    pickup_recheck: bool = Field(default=False, description="요청에 적힌 분의 등록 연결이 바뀌어 직접 확인이 필요해요")
    unregistered_pickup: bool = False
    bus_unconfirmed: bool = Field(default=False, description="AI가 읽었거나 사람 칸과 섞인 버스 하원. 보호자에게 하원 방법 확인이 필요해요")
    bus_assigned: bool | None = Field(default=None, description="통학버스 하원일 때 하원 버스 배정 여부")
    bus_route_name: str | None = Field(default=None, description="배정된 하원 통학버스 노선 이름")
    bus_stop_name: str | None = Field(default=None, description="배정된 하원 통학버스 정류장 이름")
    medication_name: str | None = None
    medication_dose: str | None = None
    medication_time: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    confirmed_at: datetime | None = None
    completed_at: datetime | None = None
    actual_time: PickupTime | None = Field(default=None, description="선생님이 직접 적은 실제 투약 시각(HH:MM). 적지 않았으면 null")
    actual_at: datetime | None = Field(default=None, description="요청의 할 날에 속한 실제 투약 일시(KST)")
    result_line: str | None = Field(default=None, description="완료 때 남긴 처리 결과 한 줄. 그날 알림장 입력의 그 요청 자리에 들어가요")
    care_date: date | None = Field(default=None, description="투약·귀가를 할 날(KST)")
    date_unclear: bool = Field(default=False, description="분리된 부탁의 날짜를 확인해야 해요. true면 확인·완료 전에 보호자가 날짜를 정해야 해요")
    pickup_notice: PickupNotice | None = None
    care_checks: list[CareCheck] = Field(default_factory=list, description=CARE_CHECKS_NOTE)
    pickup_checks: list[CarePickupCheck] = Field(default_factory=list, description="미등록 인계자 하원에서 직접 확인한 기록(현재 판 기준). 학부모 응답에는 교직원 신원을 넣지 않아요")
    undone: CareUndone | None = Field(default=None, description="마지막으로 완료를 되돌린 기록. 다시 완료하면 사라져요")


class CareState(BaseModel):
    id: UUID
    status: RequestStatus


class CareDecisionOut(BaseModel):
    request: CareState
    care: CareOut


class RequestAccepted(BaseModel):
    id: UUID
    status: RequestStatus
    stream_url: str


class RequestAcceptedOut(BaseModel):
    request: RequestAccepted


class SourceNote(BaseModel):
    note_id: UUID
    note_date: date


class RequestWorkView(BaseModel):
    is_closed: bool = Field(default=False, description="서버가 판단한 요청 종료 여부")
    reply_done: bool = Field(default=False, description="서버가 판단한 알림장 답장 마무리 여부")

    @model_validator(mode="after")
    def default_work_state(self):
        from app.core.request_rules import request_work

        for key, value in request_work(getattr(self, "status", None)).items():
            if key not in self.model_fields_set:
                setattr(self, key, value)
        return self


class RequestView(RequestWorkView):
    assignee_role: Literal["teacher", "director"] | None = Field(default=None, description="지금 이 요청의 담당 역할")
    resolution: Literal["cancelled", "rejected"] | None = Field(
        default=None, exclude_if=lambda value: value is None, description="현재 요청의 취소 또는 거절 결과")
    id: UUID
    type: RequestReadType
    title: str | None
    status: RequestStatus
    status_label: str
    missing_fields: list[str]
    hold_until: date | None = None
    parent_confirmed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    source_note: SourceNote | None = None
    child_id: UUID | None = Field(default=None, description="어느 아이의 요청인지")
    child_name: str | None = Field(default=None, description="그 아이 이름. 아이가 둘 이상인 가정에서 나눠 보여요")


class MessageOut(BaseModel):
    sender_label: str | None = Field(default=None, description="작성자 표시 이름. 지금 보는 사람이 쓴 글이면 나")
    scope_notice_kind: str | None = Field(default=None, exclude_if=lambda value: value is None,
                                          description="교직원 전용. 실제로 나간 권한 밖 안내의 종류")
    id: int
    sender_type: Literal["user", "agent", "system"]
    sender_role: Literal["parent", "teacher", "director"] | None = Field(
        description="사람이 쓴 글이면 쓴 사람의 역할, AI·시스템 글이면 null. 화면은 이 값으로 말풍선을 나눠요")
    body: str
    created_at: datetime


class TimelineItem(BaseModel):
    stage: Literal["received", "review", "answered", "closed"] | None = None
    label: str
    at: datetime


class SlotOut(BaseModel):
    id: int
    period: Period
    room: str
    status: Literal["proposed", "chosen_by_parent", "confirmed", "discarded"]


class BookingOut(BaseModel):
    id: UUID
    room: str
    period: Period
    mode: ConsultMode = "in_person"
    expected_end_at: datetime | None = Field(default=None, description="담임이 늦어진다고 알린 이 상담의 예상 종료")
    expected_start_at: datetime | None = Field(default=None, description=(
        "앞 상담이 늦어져 이 상담이 늦게 시작할 때 예상 시작. 늦어지지 않으면 null"))
    recording_started_at: datetime | None = Field(default=None, description=(
        "녹음 중이면 켠 시각. 녹음을 껐거나 상담이 끝났거나 음성이 올라왔으면 null"))


class ConsultationModeIn(BaseModel):
    mode: ConsultMode


class ConsultationModeOut(ConsultationModeIn):
    id: UUID


class ConsultationJoinOut(BaseModel):
    room_url: str
    provider: Literal["mock", "jitsi"]
    opens_at: datetime
    closes_at: datetime


class CancellationOut(BaseModel):
    id: int
    booking_id: UUID
    period: Period
    mode: Literal["in_person", "video"]
    reason: str
    cancelled_by: Literal["teacher", "parent"]
    cancelled_at: datetime
    rescheduled: bool


class OpenHoursOut(BaseModel):
    opens: str
    closes: str


class ConsultWishOut(BaseModel):
    text: str
    at: datetime


class ConsultationOut(BaseModel):
    slots: list[SlotOut]
    chosen_slots: list[SlotOut] = Field(default_factory=list, exclude_if=lambda value: not value,
                                        description="보호자가 골랐던 시간 후보(확정·취소 뒤에도 남아요)")
    booking: BookingOut | None = None
    requested_mode: ConsultMode | None = Field(default=None, description="신청 때 보호자가 고른 방식. 고르지 않았으면 null")
    cancellations: list[CancellationOut] = Field(default_factory=list)
    off_wish: bool = Field(default=False, description="바란 때에 빈 시간이 없어 다른 때만 알려 드렸으면 true")
    open_hours: OpenHoursOut | None = Field(default=None, description="원이 상담을 받는 시간(쉬는 날이 아닌 평일). 예: 09:00~18:00")
    outside_hours: bool = Field(default=False, description="마지막으로 후보를 찾을 때 바란 때가 모두 상담 시간 밖이면 true")
    asked_teacher: bool = Field(default=False, description="선생님께 여쭤보고 답을 기다리는 중이면 true")
    question: str | None = Field(default=None, description="고를 시간이 없을 때 보호자에게 묻는 말. 없으면 null")
    wishes: list[ConsultWishOut] = Field(default_factory=list, description="'맞는 시간이 없어요'로 보호자가 알린 때, 보낸 순서대로")


class RejectionOut(BaseModel):
    reason_code: str
    reason_text: str | None = None


class SourceOut(BaseModel):
    document_title: str
    location: str | None = None
    effective_from: date | None = None


class MemoryCandidateOut(BaseModel):
    id: int
    child_name: str
    content: str
    child_id: UUID | None = None
    category: str | None = None
    items: list[str] | None = None
    existing_items: list[str] | None = None
    removed_items: list[str] | None = None
    clear_allergy: bool = False


class AllergyCheckOut(BaseModel):
    child_id: UUID
    child_name: str
    reason: Literal["silent_drop", "ambiguous", "other_child", "invalid_items", "unmatched_remove"]
    message: str
    existing_items: list[str] = Field(default_factory=list)
    dropped_items: list[str] = Field(default_factory=list)
    ambiguous_items: list[str] = Field(default_factory=list)


class LinkedRequestOut(BaseModel):
    id: UUID
    type: RequestReadType
    care_date: date | None = Field(default=None, description="투약·귀가를 할 날(KST)")
    status: RequestStatus
    why: Literal["split", "day", "med"] = Field(description="split=이 글에 함께 적힌 부탁·질문을 따로 접수했어요, day=같은 부탁의 다른 날이에요, med=같은 날 함께 부탁한 다른 약이에요")
    title: str | None = Field(default=None, exclude_if=lambda value: value is None, description="med이면 그 약의 이름·양·먹일 때")
    message_id: int | None = Field(default=None, description="split이면 그 부탁이 있던 보호자 글")


class RequestDetailOut(BaseModel):
    """학부모용. 위험 등급·보류 이유·도구 호출·처리한 교직원은 넣지 않는다(계약표 2.1)."""

    request: RequestView
    messages: list[MessageOut]
    timeline: list[TimelineItem]
    consultation: ConsultationOut | None = None
    rejection: RejectionOut | None = None
    sources: list[SourceOut] = Field(default_factory=list)
    care: CareOut | None = None
    memory_candidates: list[MemoryCandidateOut] = Field(default_factory=list)
    allergy_check: AllergyCheckOut | None = Field(default=None, exclude_if=lambda value: value is None)
    linked: list[LinkedRequestOut] = Field(default_factory=list, description="이 요청에서 나왔거나 함께 접수한 보호자의 다른 요청. 보호자에게만 줘요")
