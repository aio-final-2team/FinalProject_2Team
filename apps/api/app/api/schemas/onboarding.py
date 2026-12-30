"""원 찾기·원 개설·반과 원아 명단의 입력과 응답이에요."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.api.schemas.base import BaseModel

from app.core.schedule import KST

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class DirectoryOut(BaseModel):
    id: UUID
    name: str
    kind: Literal["private_kindergarten", "public_kindergarten", "daycare"]
    address: str | None
    region: str | None
    claimed: bool


class DirectoryList(BaseModel):
    items: list[DirectoryOut]


class DirectorIn(BaseModel):
    directory_id: UUID
    business_no: str = Field(pattern=r"^(?:[0-9]{10}|[0-9]{3}-[0-9]{2}-[0-9]{5})$")
    opened_on: date
    representative_name: Name


class OrgPhone(BaseModel):
    # 지역번호(02·031…)·인터넷 전화·휴대폰은 0으로 시작하고, 대표번호는 1588 같은 8자리예요.
    phone: str | None = Field(pattern=r"^(?:0[0-9]{1,3}-?[0-9]{3,4}-?[0-9]{4}|1[0-9]{3}-?[0-9]{4})$",
                              description="원 대표 전화번호. null이면 지워요")


class ClassroomIn(BaseModel):
    name: Name
    age_group: int | None = Field(ge=3, le=5)
    school_year: int = Field(ge=1900, le=2200)


class ClassroomOut(ClassroomIn):
    id: UUID


class ClassroomResponse(BaseModel):
    classroom: ClassroomOut


class StaffIn(BaseModel):
    is_homeroom: bool


class StaffOut(StaffIn):
    classroom_id: UUID
    user_id: UUID


class StaffResponse(BaseModel):
    staff: StaffOut


class ChildIn(BaseModel):
    classroom_id: UUID
    display_name: Name
    birth_date: date

    @field_validator("birth_date")
    @classmethod
    def born_already(cls, value):
        if value is None or value > datetime.now(KST).date():
            raise ValueError("생년월일을 다시 확인해 주세요.")
        return value


class ChildPatch(ChildIn):
    model_config = ConfigDict(extra="forbid")
    classroom_id: UUID | None = None
    display_name: Name | None = None
    birth_date: date | None = None

    @model_validator(mode="after")
    def supplied_values(self):
        if not self.model_fields_set or any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("바꿀 값을 하나 이상 넣어 주세요. 빈 값으로 지울 수는 없어요.")
        return self


class RosterChildOut(BaseModel):
    id: UUID
    classroom_id: UUID
    display_name: str
    birth_date: date | None


class ChildResponse(BaseModel):
    child: RosterChildOut
