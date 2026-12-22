"""교직원 글의 발신자와 원은 인증 정보에서만 얻는다."""
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import Field, model_validator

from agents.guardrails.injection import suspicious_chunk
from app.api.schemas.base import BaseModel
from app.api.schemas.consultation_notes import ConsultationContent


class StaffInstruction(BaseModel, extra="forbid"):
    classroom_id: UUID
    child_id: UUID | None = None
    body: str = Field(min_length=1, max_length=2000)
    client_request_id: UUID = Field(default_factory=uuid4)
    work_type: Literal["inquiry", "consult_prep", "consult_summary"] | None = None
    transcript: str | None = Field(default=None, min_length=1, max_length=50000, repr=False)

    @property
    def consultation(self):
        return self.work_type in ("consult_prep", "consult_summary")

    @model_validator(mode="after")
    def consultation_target(self):
        if self.consultation and not self.child_id:
            raise ValueError("상담할 아이를 선택해 주세요")
        if (self.work_type == "consult_summary") != bool(self.transcript) or suspicious_chunk(self.transcript or ""):
            raise ValueError("상담 요약에만 담임 대본을 넣어 주세요")
        return self

    def source_id(self, user):
        key = uuid5(user.id, f"{self.classroom_id}/{self.child_id}/{self.client_request_id}")
        return uuid5(key, self.work_type) if self.consultation else key


class StaffReceipt(BaseModel):
    source_id: UUID


class PreparationMemo(BaseModel):
    summaries: list[str]
    observations: list[str]


class SummaryDraft(BaseModel):
    status: Literal["draft"]
    content: ConsultationContent
