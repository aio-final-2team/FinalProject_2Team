"""내 아이 앨범으로 영상 만들기를 접수하고 완성된 파일을 받아요."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.routes.feed import OpenPhotoResponse
from app.api.schemas.common import errors
from app.core import growth_videos, jobs, media
from app.core.auth import CurrentUser, current_user
from app.core.errors import ApiError

router = APIRouter(tags=["성장 영상"])


class GrowthVideoPhoto(BaseModel):
    file_url: str
    created_at: datetime
    lane: Literal["class", "org"]


class GrowthVideo(BaseModel):
    id: UUID
    child_id: UUID
    status: Literal["queued", "running", "done", "failed", "expired"]
    created_at: datetime
    size_bytes: int | None = None
    error: str | None = None
    file_url: str | None = None
    photos: list[GrowthVideoPhoto] = Field(default_factory=list)


class GrowthVideos(BaseModel):
    items: list[GrowthVideo]


@router.get("/children/{child_id}/growth-videos", response_model=GrowthVideos, responses=errors(401, 403, 404, 422))
def made(child_id: UUID, user: CurrentUser = Depends(current_user)):
    """이 아이의 가장 최근 영상이에요(없으면 빈 목록). 화면을 나갔다 와도 만든 영상을 다시 열어요."""
    return {"items": growth_videos.latest(user, child_id)}


@router.post("/children/{child_id}/growth-videos", status_code=202, response_model=GrowthVideo,
             responses=errors(401, 403, 404, 422))
def create(child_id: UUID, background_tasks: BackgroundTasks, user: CurrentUser = Depends(current_user)):
    row, created = growth_videos.create(user, child_id)
    if created:
        jobs.dispatch("growth_video", row["id"], background_tasks)
    return row


@router.get("/growth-videos/{video_id}", response_model=GrowthVideo, responses=errors(401, 403, 404, 422))
def detail(video_id: UUID, user: CurrentUser = Depends(current_user)):
    return growth_videos.detail(user, video_id)


@router.get("/growth-videos/{video_id}/file", response_class=StreamingResponse,
            responses={200: {"content": {"video/mp4": {"schema": {"type": "string", "format": "binary"}}}},
                       **errors(401, 403, 404, 422)})
def file(video_id: UUID, user: CurrentUser = Depends(current_user)):
    row = growth_videos.detail(user, video_id)
    if row["status"] != "done":
        raise ApiError(404, "NOT_FOUND")
    try:
        handle = media.path(row["storage_path"]).open("rb")
    except FileNotFoundError:
        raise ApiError(404, "NOT_FOUND") from None
    return OpenPhotoResponse(handle, {"media_type": "video/mp4"})
