"""교사 정리 화면에는 얼굴 후보를, 학부모에게는 공개된 사진 주소만 줘요."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import MAX_CLASS_PHOTOS


class Candidate(BaseModel):
    child_id: UUID
    percent: int


class FaceView(BaseModel):
    id: UUID
    box: list[float]
    det: float
    decision: Literal["auto", "ambiguous", "unknown"]
    child_id: UUID | None
    candidates: list[Candidate]
    decided_by: UUID | None
    decided_at: datetime | None


class ClassPhoto(BaseModel):
    id: UUID
    classroom_id: UUID
    taken_on: date
    status: Literal["processing", "blurry", "ready", "published", "removed"]
    media_type: str
    size_bytes: int
    blur_score: float | None
    file_url: str


class TeacherPhoto(ClassPhoto):
    faces: list[FaceView]


class PhotoList(BaseModel):
    items: list[ClassPhoto]


class ChildGroup(BaseModel):
    child_id: UUID
    photo_ids: list[UUID]


class Review(FaceView):
    photo_id: UUID


class PhotoDay(BaseModel):
    items: list[TeacherPhoto]
    children: list[ChildGroup]
    blurry: list[UUID]
    review: list[Review]
    unclassified: list[UUID]


class FaceAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID | None


class AssignmentResult(FaceAssignment):
    photo_id: UUID
    face_id: UUID


class PublishPhotos(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_ids: list[UUID] = Field(min_length=1, max_length=MAX_CLASS_PHOTOS)


class ActivitySuggestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    taken_on: date
    photo_ids: list[UUID] = Field(min_length=1, max_length=MAX_CLASS_PHOTOS)
    teacher_activity: str = Field(min_length=1, max_length=2000)
    observation: str = Field(default="", max_length=2000)


class ActivitySuggestionOut(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    photo_ids: list[UUID]
    source: Literal["teacher_record"] = "teacher_record"
