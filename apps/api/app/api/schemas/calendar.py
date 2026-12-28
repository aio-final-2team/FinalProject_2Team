"""[제안] 원 일정 조회 응답이에요."""

from datetime import date as Date
from typing import Annotated
from uuid import UUID

from pydantic import Field, model_validator

from app.api.schemas.base import BaseModel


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
    conflict: bool  # 다른 자료가 같은 일정을 2주 안의 다른 날로 적었으면 true예요(반복 행사는 아니에요)
    conflict_dates: list[Date]  # 그 시작일들이에요. 충돌이 없으면 빈 목록이에요
    confirmed: bool  # 선생님·원장이 확인한 일정이면 true예요. 학부모에겐 true인 것만 가요
    event_id: UUID | None  # 확인한 일정의 id예요(지울 때 써요). 확인 전 후보는 null이에요
    closed: bool  # 확인한 일정이 원 쉬는 날(휴원·방학)이면 true예요


class CalendarOut(BaseModel):
    items: list[CalendarItem]
    closed_days: list[Date]  # 조회 구간(앞 366일) 안의 원 쉬는 날: 주말·HOLIDAYS·확인한 쉬는 날(schedule.school_day 하나로 정해요)


CLOSED_MAX_DAYS = 60  # 쉬는 날 한 건의 길이(시작·끝 포함). 연도를 잘못 적은 기간이 상담 후보·다음 등원일을 지우지 않게 해요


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
    replaces: EventBefore | None = None  # 같은 자료·이름의 이 일정을 새 값으로 옮겨요(한 번에 넣고 지워요)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_date is not None and self.end_date < self.date:
            raise ValueError("끝나는 날이 시작일보다 빨라요")
        if self.closed and self.end_date is not None and (self.end_date - self.date).days >= CLOSED_MAX_DAYS:
            raise ValueError(f"쉬는 날은 {CLOSED_MAX_DAYS}일까지 한 번에 적어요")
        self.title = self.title.strip()
        return self
