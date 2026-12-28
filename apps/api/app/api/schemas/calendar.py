"""[제안] 원 일정 조회 응답이에요."""

from datetime import date as Date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.api.schemas.base import BaseModel
from app.core.calendar import CLOSED_MAX_DAYS


class CalendarSource(BaseModel):
    document_id: UUID
    document_title: str
    location: str


class CalendarItem(BaseModel):
    date: Date
    end_date: Date | None
    title: str
    document_id: UUID  # 아래 세 칸은 sources의 첫 자료와 같아요
    document_title: str
    location: str
    sources: list[CalendarSource]  # 같은 일정을 적은 자료 전부예요
    conflict: bool  # 다른 자료와 다르게 적혀 있어서 맞는 쪽을 아직 고르지 않았으면 true예요
    conflict_dates: list[Date]  # 그 시작일들이에요. 엇갈림이 없으면 빈 목록이에요
    conflict_group_id: UUID | None = None  # 그 엇갈림의 번호예요. 자료 응답 conflicts의 id와 같아요
    confirmed: bool  # 선생님·원장이 확인한 일정이면 true예요. 학부모에겐 true인 것만 가요
    event_id: UUID | None  # 확인한 일정의 id예요(지울 때 써요). 확인 전 후보는 null이에요
    candidate_id: UUID | None = None  # 확인 전 후보의 id예요. 확인할 때 replaces.event_id로, 뺄 때 지우기로 보내요
    occasion: UUID | None = None  # 행사 한 번의 번호예요. 자료마다 이름이 달라도 같은 행사면 같아요
    kind: Literal["event", "period"] = "event"  # 그날 모이는 일인지, 신청 기간·방학처럼 걸쳐 있는 일인지예요
    closed: bool  # 확인한 일정이 원 쉬는 날(휴원·방학)이면 true예요


class CheckingEvent(BaseModel):
    id: UUID
    title: str


class CalendarOut(BaseModel):
    items: list[CalendarItem]
    closed_days: list[Date]  # 조회 구간(앞 366일) 안의 원 쉬는 날: 주말·HOLIDAYS·확인한 쉬는 날(schedule.school_day 하나로 정해요)
    checking: list[CheckingEvent] = []  # 학부모에게만 채워요. 날짜가 엇갈려 원에서 확인 중인 행사라 items에는 없어요


class EventBefore(BaseModel):
    """화면이 보여 준 '바꾸기 전' 일정이에요. 지금 값과 다르면 바꾸지 않고 409를 줘요."""
    event_id: UUID
    date: Date
    end_date: Date | None = None
    closed: bool = False


class EventIn(BaseModel):
    document_id: UUID  # 이 일정이 나온 통신문·자료예요. 학부모가 일정을 누르면 이 자료를 열어요
    title: Annotated[str, Field(min_length=1, max_length=100)]
    date: Date
    end_date: Date | None = None
    closed: bool = False  # 휴원·방학처럼 원이 쉬는 날이면 true
    kind: Literal["event", "period"] | None = None  # 비우면 자료에서 읽은 종류를 그대로 둬요
    replaces: EventBefore | None = None  # 같은 자료나 같은 행사의 이 일정(확인 전 후보도 돼요)을 새 값으로 옮겨요(한 번에 넣고 지워요)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_date is not None and self.end_date < self.date:
            raise ValueError("끝나는 날이 시작일보다 빨라요")
        if self.closed and self.end_date is not None and (self.end_date - self.date).days >= CLOSED_MAX_DAYS:
            raise ValueError(f"쉬는 날은 {CLOSED_MAX_DAYS}일까지 한 번에 적어요")
        self.title = self.title.strip()
        return self
