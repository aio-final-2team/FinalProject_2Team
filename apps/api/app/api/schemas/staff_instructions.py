"""교직원 글의 발신자와 원은 인증 정보에서만 얻는다."""
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import Field

from app.api.schemas.base import BaseModel


class StaffInstruction(BaseModel, extra="forbid"):
    classroom_id: UUID
    child_id: UUID | None = None
    body: str = Field(min_length=1, max_length=2000)
    client_request_id: UUID = Field(default_factory=uuid4)
    work_type: Literal["inquiry"] | None = None

    def source_id(self, user):
        return uuid5(user.id, f"{self.classroom_id}/{self.child_id}/{self.client_request_id}")


class StaffReceipt(BaseModel):
    source_id: UUID
