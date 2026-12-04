"""초대 코드·보호자 연결 요청의 입력과 공개할 정보예요."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.api.schemas.base import BaseModel

from app.core.signup import INVITE_ALPHABET, normalize_phone

Relation = Literal["mother", "father", "grandparent", "other"]


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["teacher", "guardian"]
    phone: str = Field(max_length=32)
    child_id: UUID | None = None
    relation: Relation | None = None

    @field_validator("phone")
    @classmethod
    def phone_number(cls, value):
        return normalize_phone(value)

    @model_validator(mode="after")
    def target(self):
        if ((self.kind == "teacher" and (self.child_id is not None or self.relation is not None))
                or (self.kind == "guardian" and (self.child_id is None or self.relation is None))):
            raise ValueError("보호자 초대에는 아이와 관계를, 선생님 초대에는 번호만 넣어 주세요.")
        return self


class InviteOut(InviteIn):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    created_by: UUID
    expires_at: datetime
    used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class InviteResponse(BaseModel):
    invite: InviteOut
    dev_code: str | None = None


class InviteList(BaseModel):
    items: list[InviteOut]


class JoinIn(BaseModel):
    code: str = Field(min_length=8, max_length=8)
    child_birth_date: date | None = None

    @field_validator("code")
    @classmethod
    def invite_code(cls, value):
        if any(letter not in INVITE_ALPHABET for letter in value):
            raise ValueError("받은 초대 코드 여덟 글자를 넣어 주세요.")
        return value


class JoinRequestOut(BaseModel):
    id: UUID
    invite_id: UUID
    child_id: UUID
    child_name: str
    classroom_id: UUID
    display_name: str
    relation: Relation
    status: Literal["pending", "approved", "rejected"]
    created_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None


class JoinRequestResponse(BaseModel):
    join_request: JoinRequestOut


class JoinRequestList(BaseModel):
    items: list[JoinRequestOut]
