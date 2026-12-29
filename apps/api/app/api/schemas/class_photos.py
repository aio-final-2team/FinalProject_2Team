"""교사 정리 화면에는 얼굴 후보를, 학부모에게는 공개된 사진 주소만 줘요."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StrictBool

from app.api.schemas.base import BaseModel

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
    status: Literal["processing", "blurry", "ready", "published", "removed", "failed"]
    media_type: str
    size_bytes: int
    blur_score: float | None
    file_url: str
    same_file_key: str | None = Field(default=None, description="같은 원에서 파일이 같으면 값이 같아요. 반 사진과 소식에 같은 파일이 있으면 앨범에서 한 번만 보여요")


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
    no_children: list[UUID] = Field(default_factory=list,
                                    description="얼굴을 못 찾았고 선생님이 '아이 없음'으로 답한 사진")


class FaceAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_id: UUID | None


class AssignmentResult(FaceAssignment):
    photo_id: UUID
    face_id: UUID


class NoChildrenConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool


class PhotoChildren(BaseModel):
    model_config = ConfigDict(extra="forbid")
    child_ids: list[UUID] = Field(max_length=MAX_CLASS_PHOTOS)


class PublishPhotos(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo_ids: list[UUID] = Field(min_length=1, max_length=MAX_CLASS_PHOTOS)
