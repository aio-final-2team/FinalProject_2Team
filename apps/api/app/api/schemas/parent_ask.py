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


class ParentAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID
    text: Said
    recent: list[Said] = Field(default_factory=list, max_length=3)
    opened_note_date: dt.date | None = None
    previous_look: list[Shown] = Field(default_factory=list, max_length=MAX_LOOK, description="바로 앞 답에서 보여 준 기간. 이어 묻는 말이면 이 기간을 이어 써요")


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


class Send(BaseModel):
    type: Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
    date: dt.date | None = None
    care: SendCare | None = Field(default=None, description="투약·귀가일 때만. 글에 없던 칸은 비워요")
    question: bool = Field(default=False, description="투약·귀가 글에 선생님의 답을 바라는 물음이 따로 있어요. 보내면 문의로 따로 접수돼요")


class Remaining(BaseModel):
    what: What
    need: dt.date | None = Field(default=None, exclude_if=lambda value: value is None)
    from_: dt.date | None = Field(None, alias="from")
    to: dt.date | None = None
    reason: Literal["count", "period", "expired", "future", "invalid"]
    model_config = ConfigDict(populate_by_name=True)


class ParentAskOut(BaseModel):
    source: Literal["ai", "rule"]
    look: list[Look]
    remaining: list[Remaining] = Field(default_factory=list)
    send: Send | None
    risk_level: Literal["normal", "urgent"]


class SuppliesItem(BaseModel):
    document_title: str
    lines: list[str]


class SuppliesOut(BaseModel):
    date: dt.date
    items: list[SuppliesItem]
