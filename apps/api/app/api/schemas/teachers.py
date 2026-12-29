"""70번 API: 원장이 카드 담당을 바꿀 때 고를 같은 기관 선생님 목록이에요."""

from uuid import UUID

from pydantic import Field

from app.api.schemas.base import BaseModel


class TeacherClassroom(BaseModel):
    id: UUID
    name: str


class TeacherItem(BaseModel):
    id: UUID
    display_name: str
    classrooms: list[TeacherClassroom]


class TeachersOut(BaseModel):
    items: list[TeacherItem]
    classrooms: list[TeacherClassroom] = Field(default_factory=list, description="같은 기관의 모든 반(이름순). 맡은 선생님이 아직 없는 반도 들어 있어요")
