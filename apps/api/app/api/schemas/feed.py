"""[제안] v0.7 피드·앨범 응답."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import UploadFile
from pydantic import ConfigDict, Field, StrictBool

from app.api.schemas.base import BaseModel

from app.api.schemas.common import Page
from app.core.constants import MAX_PHOTOS


class PostUpload(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    files: list[UploadFile] = Field(default=[], max_length=MAX_PHOTOS)
    child_ids: str = "[]"
    notify: bool = False


class PhotoView(BaseModel):
    id: UUID
    post_id: UUID
    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int
    created_at: datetime
    file_url: str
    blurry: bool = False
    similar_photo_ids: list[UUID] = []
    same_file_key: str | None = Field(default=None, description="같은 원에서 파일이 같으면 값이 같아요. 반 사진과 소식에 같은 파일이 있으면 앨범에서 한 번만 보여요")


class FaceReview(BaseModel):
    face_id: UUID
    box: list[float]
    child_id: UUID
    percent: int


class FaceConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: bool


class Engagement(BaseModel):
    like_count: int
    liked_by_me: bool
    comment_count: int


class PostView(Engagement):
    id: UUID
    lane: Literal["class", "org"]
    classroom_id: UUID | None
    author_id: UUID
    author_label: str | None = Field(None, description="우리 반 글의 글쓴이(예: 하늘이 보호자). 그 반 아이 이름만 써요. 원 소식은 null")
    body: str
    status: Literal["published", "hidden"]
    created_at: datetime
    photos: list[PhotoView]
    share_neighborhood: bool


class PostResponse(BaseModel):
    post: PostView


class PostList(Page):
    items: list[PostView]


class Album(Page):
    items: list[PhotoView]


class HidePost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["hidden"]


class NeighborhoodPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    share_neighborhood: StrictBool


class NeighborhoodShared(PostResponse):
    notice: str | None


class NeighborhoodPost(Engagement):
    id: UUID
    body: str
    created_at: datetime
    author_label: str
    photos: list[PhotoView]


class NeighborhoodList(Page):
    items: list[NeighborhoodPost]


class CommentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    reply_to: UUID | None = Field(None, description="답할 댓글이나 답글. 답글에 답해도 같은 원댓글 밑에 붙어요")


class CommentLikes(BaseModel):
    like_count: int
    liked_by_me: bool


class CommentView(CommentLikes):
    id: UUID
    post_id: UUID
    body: str
    created_at: datetime
    author_label: str
    can_delete: bool
    parent_id: UUID | None = Field(None, description="답글이면 원댓글. 원댓글이면 null")
    reply_to_label: str | None = Field(None, description="답글에 단 답글이면 받은 사람 이름")
    deleted: bool = Field(False, description="지웠지만 답글이 남아 자리만 보이는 원댓글")


class CommentResponse(BaseModel):
    comment: CommentView


class CommentList(Page):
    items: list[CommentView]
