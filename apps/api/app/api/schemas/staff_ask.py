"""[제안] 교직원 자료 질문의 입력과 검증된 출처예요."""

from datetime import date
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints

from app.api.schemas.base import BaseModel
from typing import Annotated, Any, Literal


Said = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ActionKind = Literal["event_move", "event_add", "event_closed", "record_add", "busy_add"]


class StaffRecent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Said
    answer: Annotated[str, StringConstraints(max_length=2000)] = ""
    context_token: Annotated[str, StringConstraints(max_length=1024)] = ""


class ShownActionField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    text: Said


class PendingAction(BaseModel):
    """아직 누르지 않은 카드의 표시만 받아요. 실행 주소·본문·ID는 받지 않아요."""
    model_config = ConfigDict(extra="forbid")
    kind: ActionKind
    title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    before: list[ShownActionField] | None = Field(default=None, max_length=8)
    after: list[ShownActionField] = Field(default_factory=list, max_length=8)


class StaffAskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    recent: list[StaffRecent] = Field(default_factory=list, max_length=3)
    pending_actions: list[PendingAction] = Field(default_factory=list, max_length=3)


class StaffEvidence(BaseModel):
    document_id: UUID
    title: str
    location: str
    effective_date: date | None


class ActionField(BaseModel):
    key: str
    label: str
    text: str  # 화면에 그대로 보이는 글. 예: 12월 4일 (금)
    value: str  # 전·후를 견줄 원래 값


class ActionStep(BaseModel):
    method: Literal["POST", "DELETE"]
    path: str
    body: dict[str, Any] | None


class ActionCard(BaseModel):
    """말로 시킨 일의 확인 카드예요. 서버는 아직 바꾸지 않았고, 화면이 누른 사람 권한으로 steps를 불러요."""
    kind: ActionKind
    title: str
    before: list[ActionField] | None  # 새로 넣는 일이면 null
    after: list[ActionField]
    steps: list[ActionStep]
    note: str | None


class StaffAskOut(BaseModel):
    context_token: str | None = Field(default=None, exclude_if=lambda value: value is None,
                                     description="가린 일반 답의 사용자·원·역할과 유효기간을 확인하는 문맥 근거예요")
    context_answer: str | None = Field(default=None, exclude_if=lambda value: value is None,
                                      description="다음 대화에만 쓰는 가린 답이에요. 아이 기록 도구를 쓴 답은 빈 글이에요")
    task_keys: list[Literal["today", "left", "notes", "consult"]] = Field(
        default_factory=list, exclude_if=lambda tasks: not tasks)
    show_care_link: bool = Field(default=False, exclude_if=lambda show: not show)
    display_answer: str | None = Field(default=None, exclude_if=lambda value: value is None)
    answer: str
    evidence: list[StaffEvidence]
    conflict: bool = False
    actions: list[ActionCard] = []  # 선생님이 누르면 할 일. 묻기만 했으면 빈 목록
