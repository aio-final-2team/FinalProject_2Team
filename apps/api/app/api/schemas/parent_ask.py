"""[제안] 학부모 '묻고 전하기'의 첫 판단. 계획만 돌려주고 글은 저장하지 않아요."""

import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints

from app.api.schemas.base import BaseModel
from app.core.parent_ask import MAX_LOOK

Said = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
What = Literal["photos", "supplies", "child_day", "meal", "medication", "pickup", "calendar", "notices",
               "my_requests", "consultation", "bus"]


class Shown(BaseModel):
    """화면이 바로 앞 답에서 보여 준 기간. 날짜만 받아요"""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: dt.date = Field(alias="from")
    to: dt.date


class JustSent(BaseModel):
    """이 대화에서 방금 선생님께 전한 요청"""
    model_config = ConfigDict(extra="forbid")
    type: Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
    text: Said
    dates: list[dt.date] = Field(default_factory=list, max_length=32, description="투약·귀가로 접수한 날 모두. 날을 늘려 달라는 글이면 이 날은 빼고 늘어난 날만 줘요")
    teacher_asked: bool = Field(default=False, description="선생님이 더 알려 달라고 한 상태예요. 짧은 대답도 보태는 말이에요")


class OpenCardCare(BaseModel):
    """화면에 열린 미전송 카드의 돌봄 칸. 등록 번호는 받지 않아요."""
    model_config = ConfigDict(extra="forbid")
    medication_name: str | None = Field(default=None, max_length=100)
    medication_dose: str | None = Field(default=None, max_length=100)
    medication_time: str | None = Field(default=None, max_length=100)
    pickup_name: str | None = Field(default=None, max_length=100)
    pickup_relation: str | None = Field(default=None, max_length=100)
    pickup_time: str | None = Field(default=None, max_length=100)
    pickup_method: Literal["person", "bus"] | None = None


class OpenCard(BaseModel):
    """보호자 화면에 열려 있는 미전송 확인 카드"""
    model_config = ConfigDict(extra="forbid")
    type: Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
    body: str = Field(default="", max_length=2000)
    dates: list[dt.date] = Field(default_factory=list, max_length=32)
    care: OpenCardCare | None = None
    meds: list["SendMed"] = Field(default_factory=list, max_length=12)
    person_chosen: bool = Field(default=False, description="등록된 분을 골라 둔 하원 카드예요. 그분의 이름과 관계는 보내지 않아요")


class ParentAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID
    text: Said
    recent: list[Said] = Field(default_factory=list, max_length=3)
    opened_note_date: dt.date | None = None
    previous_look: list[Shown] = Field(default_factory=list, max_length=MAX_LOOK, description="바로 앞 답에서 보여 준 기간. 이어 묻는 말이면 이 기간을 이어 써요")
    chosen_type: Literal["medication", "pickup"] | None = Field(default=None, description=(
        "확인 카드에서 종류를 이미 골랐으면 그 종류. 글에서 할 날만 읽어 send로 주고, look은 비워요"))
    just_sent: JustSent | None = Field(default=None, description="전한 뒤에 이어 쓴 글이면 방금 전한 요청. 첫 글이면 생략해요")
    open_cards: list[OpenCard] = Field(default_factory=list, max_length=6, description="화면에 열려 있는 미전송 확인 카드 목록")


class Look(BaseModel):
    what: What
    need: dt.date | None = Field(default=None, exclude_if=lambda value: value is None)
    from_: dt.date = Field(alias="from")
    to: dt.date
    model_config = ConfigDict(populate_by_name=True)


class SendCare(BaseModel):
    """글에 글자 그대로 있던 투약·귀가 값. 확인 카드에 미리 채우고, 보내면 선생님이 받는 값이 돼요"""
    medication_name: str | None = None
    medication_dose: str | None = None
    medication_time: str | None = None
    pickup_name: str | None = None
    pickup_relation: str | None = None
    pickup_time: str | None = Field(default=None, exclude_if=lambda value: value is None)
    pickup_method: Literal["person", "bus"] | None = Field(default=None, exclude_if=lambda value: value is None)


class SendMed(BaseModel):
    """글에 적힌 약 하나"""
    medication_name: str | None = None
    medication_dose: str | None = None
    medication_time: str | None = None


class Send(BaseModel):
    type: Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
    date: dt.date | None = None
    care: SendCare | None = Field(default=None, description="투약·귀가일 때만. 글에 없던 칸은 비워요")
    meds: list[SendMed] = Field(default_factory=list, exclude_if=lambda value: not value, description=(
        "투약 글에 원에서 먹일 약이 둘 이상이면 모두(한 약을 두 번 먹이면 두 줄). 이때 care의 칸은 비어 있고, 접수할 때 medications로 보내요"))
    date_unclear: bool = Field(default=False, exclude_if=lambda value: not value, description=(
        "투약·귀가 글에 날 이야기가 있는데 며칠인지 못 정했어요. 보호자가 카드에서 날을 골라야 해요. 날 이야기가 없으면 이 칸도 없고 오늘 일로 봐요"))
    dates: list[dt.date] = Field(default_factory=list, exclude_if=lambda value: not value,
                                 description="투약·귀가를 여러 날 부탁했으면 원이 여는 날 모두. 이때 date는 null이고, 접수할 때 care_dates로 보내요")
    closed: list[dt.date] = Field(default_factory=list, exclude_if=lambda value: not value,
                                  description="글에 적힌 날 가운데 원이 쉬어서 뺀 날")
    extends_sent: bool = Field(default=False, exclude_if=lambda value: not value, description="방금 전한 투약·귀가의 날을 늘리는 부탁이에요. 늘어난 날만 담겨요")
    more: bool = Field(default=False, exclude_if=lambda value: not value, description="31일 뒤의 날도 적혀 있어 그 뒤는 뺐어요")
    question: bool = Field(default=False, description="투약·귀가 글에 선생님의 답을 바라는 물음이 따로 있어요. 보내면 문의로 따로 접수돼요")
    body: str | None = Field(default=None, exclude_if=lambda value: value is None, description="이 부탁에 해당하는 원문")


class Remaining(BaseModel):
    what: What
    need: dt.date | None = Field(default=None, exclude_if=lambda value: value is None)
    from_: dt.date | None = Field(None, alias="from")
    to: dt.date | None = None
    reason: Literal["count", "period", "expired", "future", "invalid"]
    model_config = ConfigDict(populate_by_name=True)


CancelKind = Literal["medication", "pickup", "consultation", "any"]


class ParentAskOut(BaseModel):
    source: Literal["ai", "rule"]
    look: list[Look]
    remaining: list[Remaining] = Field(default_factory=list)
    send: Send | None
    risk_level: Literal["normal", "urgent"]
    adds_to_sent: bool = Field(default=False, exclude_if=lambda value: not value, description=(
        "just_sent에 보태는 말이에요. 화면이 그 요청의 대화에 붙여요. 새 부탁이 섞였으면 false이고 send를 줘요"))
    cancel: CancelKind | None = Field(default=None, exclude_if=lambda value: value is None, description=(
        "이미 보낸 부탁을 취소하려는 뜻이에요. 화면이 취소할 수 있는 부탁을 카드로 보여 주고 보호자가 단추를 눌러 취소해요"))
    sends: list[Send] = Field(default_factory=list, exclude_if=lambda value: not value, description=(
        "정리한 부탁 카드 목록 전체(안 바뀐 카드 포함, 순서 유지)"))
    cards_changed: bool | None = Field(default=None, exclude_if=lambda value: value is None, description=(
        "open_cards를 받았을 때 카드가 바뀌었는지. 조회만 했거나 못 읽었으면 false"))


class SuppliesItem(BaseModel):
    document_title: str
    lines: list[str]


class SuppliesOut(BaseModel):
    date: dt.date
    items: list[SuppliesItem]
    closed: bool = Field(default=False, exclude_if=lambda value: not value, description="물은 날이 확정된 쉬는 날(주말·공휴일·휴원·방학)이에요")
    closed_name: str | None = Field(default=None, exclude_if=lambda value: value is None, description="쉬는 날의 이름(예: 겨울방학·신정). 주말이면 없어요")
    checking: bool = Field(default=False, exclude_if=lambda value: not value, description="쉬는 날 여부가 아직 원에서 확인 중이에요")
    next_school_day: dt.date | None = Field(default=None, exclude_if=lambda value: value is None, description="물은 날이 쉬는 날일 때 다음 등원일이에요")
