"""[제안] 확인·동의 저장·조회·선택 동의 끄기와 반 현황이에요."""

from datetime import datetime
from uuid import UUID

from pydantic import ConfigDict

from app.api.schemas.base import BaseModel


class ConsentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[str]
    terms_version: str


class ConsentItem(BaseModel):
    item: str
    label: str
    required: bool  # false는 선택 동의(동의하지 않아도 가입돼요)
    agreed_at: datetime | None


class ConsentOut(BaseModel):
    terms_version: str
    complete: bool
    items: list[ConsentItem]


class ChildConsent(BaseModel):
    child_id: UUID
    display_name: str
    guardians_total: int
    guardians_complete: int
    complete: bool


class ClassroomConsents(BaseModel):
    items: list[ChildConsent]
