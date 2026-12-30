"""로그인·내 정보(API 설계 문서 1.2, 3.7)."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.api.schemas.base import BaseModel

from app.api.schemas.photos import ProfilePhoto
from app.api.schemas.teachers import TeacherClassroom


class LoginIn(BaseModel):
    login_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=4096)


class UserOut(BaseModel):
    id: UUID
    role: Literal["parent", "teacher", "director"]
    display_name: str
    org_id: UUID
    consents_complete: bool
    classroom_ids: list[UUID] = Field(default_factory=list, description="담임만. 대체 담임은 기간 안인 반만")
    classrooms: list[TeacherClassroom] = Field(default_factory=list, description="classroom_ids와 같은 반의 ID·이름. 담임만")


class ChildOut(BaseModel):
    id: UUID
    display_name: str
    classroom_id: UUID
    birth_date: date | None = None
    profile_photo: ProfilePhoto | None = Field(default=None, description="없으면 null. 화면은 이름 글자를 보여 줘요")
    classroom_name: str | None = Field(default=None, exclude_if=lambda value: value is None, description="아이가 속한 반 이름. 학부모 화면 머리에 써요")


class ChildCareNote(BaseModel):
    id: int
    category: str | None = Field(default=None, description="투약·알레르기·귀가·건강 중 하나. 분류가 없으면 null")
    content: str
    confirmed_at: datetime | None = None


class ClassChildOut(ChildOut):
    care_notes: list[ChildCareNote] = Field(default_factory=list, description="보호자가 확인한 돌봄 메모(새것부터). 그 반 담임·같은 원 원장이 보는 화면용이에요. 담임이 'AI에게 묻기'에서 물으면 이름을 가린 글만 찾는 AI에 보내요")


class ChildList(BaseModel):
    items: list[ClassChildOut]


class MembershipOut(BaseModel):
    user_id: UUID
    org_id: UUID
    org_name: str
    role: Literal["parent", "teacher", "director"]


class MeOut(BaseModel):
    user: UserOut
    children: list[ChildOut] = Field(default_factory=list, description="학부모만")
    memberships: list[MembershipOut] = Field(default_factory=list)
    org_phone: str | None = Field(default=None, description="원장이 적어 둔 원 대표 전화번호. 아직 없으면 null이에요")


class AccountOut(BaseModel):
    id: UUID
    phone: str
    display_name: str


class LoginOut(BaseModel):
    access_token: str | None
    token_type: Literal["bearer"] = "bearer"
    user: UserOut | None
    children: list[ChildOut] = Field(default_factory=list)
    account_token: str | None = None
    account: AccountOut | None = None
    refresh_token: str | None = None
    refresh_expires_at: datetime | None = None
    memberships: list[MembershipOut] = Field(default_factory=list)


class PhoneStartIn(BaseModel):
    phone: str = Field(min_length=1, max_length=40)


class PhoneStartOut(BaseModel):
    dev_code: str | None = None


class PhoneVerifyIn(PhoneStartIn):
    code: str = Field(pattern=r"^[0-9]{6}$")


class PhoneVerifyOut(BaseModel):
    phone_token: str


class SignupIn(BaseModel):
    phone_token: str = Field(max_length=4096)
    display_name: str = Field(min_length=1, max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    kakao_link_token: str | None = Field(default=None, max_length=4096)

    @field_validator("display_name")
    @classmethod
    def meaningful_name(cls, value):
        if not value.strip():
            raise ValueError("이름을 넣어 주세요.")
        return value.strip()


class SignupOut(BaseModel):
    account_token: str
    account: AccountOut
    memberships: list[MembershipOut]
    pending_invites: int


class SwitchIn(BaseModel):
    user_id: UUID


class KakaoAuthorizeOut(BaseModel):
    state: str
    authorize_url: str


class KakaoIn(BaseModel):
    code: str = Field(min_length=1, max_length=4096)
    redirect_uri: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=1, max_length=4096)


class KakaoLinkIn(BaseModel):
    kakao_link_token: str = Field(min_length=1, max_length=4096)


class KakaoUnlinkedOut(KakaoLinkIn):
    linked: Literal[False] = False
    nickname: str


class WithdrawIn(BaseModel):
    password: str | None = Field(default=None, min_length=1, max_length=128)
