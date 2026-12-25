"""[제안] 학부모 '묻고 전하기'의 첫 판단. 계획만 돌려주고 글은 저장하지 않아요."""

import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints

from app.api.schemas.base import BaseModel

Said = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
What = Literal["photos", "supplies", "child_day", "meal", "medication", "pickup", "calendar", "notices",
               "my_requests", "consultation", "bus"]


class ParentAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID
    text: Said
    recent: list[Said] = Field(default_factory=list, max_length=3)
    opened_note_date: dt.date | None = None


class Look(BaseModel):
    what: What
    from_: dt.date = Field(alias="from")
    to: dt.date
    model_config = ConfigDict(populate_by_name=True)


class Send(BaseModel):
    type: Literal["inquiry", "consultation", "complaint", "medication", "pickup"]
    date: dt.date | None = None


class ParentAskOut(BaseModel):
    source: Literal["ai", "rule"]
    look: list[Look]
    send: Send | None
    risk_level: Literal["normal", "urgent"]
