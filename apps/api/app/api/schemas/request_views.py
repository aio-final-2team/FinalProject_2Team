"""요청·돌봄 목록과 처리 응답."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import Field
from app.api.schemas.base import BaseModel
from app.api.schemas.common import Page
from app.api.schemas.requests import (CARE_CHECKS_NOTE, BookingOut, CareCheck, CarePickupCheck, ConsultMode, MessageOut,
                                      PickupMethod, PickupNotice, PickupTime, RequestIntent, RequestStatus, RequestType, RequestWorkView)
from app.core.request_rules import WaitingState


INTENT_NOTE = "감독 AI의 알림/부탁 분류. 투약·귀가는 늘 ask, 분류가 없으면 null"


class RequestItem(RequestWorkView):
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
    consult_mode: ConsultMode | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="확정했거나 끝난 상담의 방식(대면/화상), 또는 예약 전에 보호자가 고른 방식. 상담이 아니거나 정해지지 않았으면 생략해요")
    child_id: UUID | None = Field(default=None, description="어느 아이의 요청인지")
    child_name: str | None = Field(default=None, description="그 아이 이름. 아이가 둘 이상인 가정에서 나눠 보여요")
    care_date: date | None = Field(default=None, description="투약·귀가를 할 날(KST). 다른 요청은 null")
    copied_from: UUID | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="형제 부탁에서 함께 복사해 만든 돌봄 요청의 원래 요청 ID",
    )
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
    waiting_state: WaitingState | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="지금 교직원이 처리할 차례가 아니라 기다리는 중인 상태. 할 일이거나 끝났으면 생략해요")
    waiting_card_id: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="기다리는 중인 요청에 열린 비-원장보고 카드 번호. 없거나 기다리는 중이 아니면 생략해요")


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
    pickup_recheck: bool = Field(default=False, description="요청에 적힌 분의 등록 연결이 바뀌어 직접 확인이 필요해요")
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
