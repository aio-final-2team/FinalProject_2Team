"""보호자 얼굴 등록 계약. multipart는 크기를 제한해 메모리에서만 읽어요."""
import json
from typing import Literal
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api.schemas.common import errors
from app.core import face_enrollment as rules
from app.core.auth import CurrentUser, current_user, require_roles
from app.core.errors import ApiError

router = APIRouter(tags=["얼굴 등록"], responses=errors(401, 403, 409, 422))
PATH = "/children/{child_id}/face-enrollment"
MAX_BODY = rules.COUNT * rules.MAX_BYTES + 64 * 1024


class State(BaseModel):
    status: Literal["none", "processing", "ready", "failed"]
    used: int
    total: int
    updated_at: datetime | None
    reason: Literal["few", "directions", "mismatch", "error"] | None = Field(
        default=None,
        description="status가 failed일 때만 와요. few=또렷한 얼굴이 모자람, directions=고개 방향이 고르지 않음, "
                    "mismatch=등록해 둔 얼굴과 달라 보임, error=서버가 끝내지 못함")
    missing: list[Literal["front", "right", "up", "left", "down"]] | None = Field(
        default=None,
        description="reason이 directions일 때만, 모자란 방향 이름(정면·오른쪽·위·왼쪽·아래). 방향을 가릴 수 없으면 칸이 없어요")


class ChildFaceState(BaseModel):
    child_id: UUID
    display_name: str
    status: Literal["none", "processing", "ready", "failed"]
    updated_at: datetime | None


class ClassroomFaceStates(BaseModel):
    items: list[ChildFaceState]


class Processing(BaseModel):
    status: Literal["processing"] = "processing"


class MemoryParser(MultiPartParser):
    spool_max_size = MAX_BODY


@router.get("/classrooms/{classroom_id}/face-enrollments", response_model=ClassroomFaceStates)
def classroom(classroom_id: UUID, user: CurrentUser = Depends(require_roles("teacher"))):
    return rules.classroom(user, classroom_id)


@router.get(PATH, response_model=State, response_model_exclude_unset=True)
def get(child_id: UUID, user: CurrentUser = Depends(current_user)):
    return rules.operate(user, child_id)


@router.delete(PATH, status_code=204)
def delete(child_id: UUID, user: CurrentUser = Depends(current_user)):
    rules.operate(user, child_id, "delete")


@router.post(PATH, status_code=202, response_model=Processing, openapi_extra={"requestBody": {"required": True,
    "content": {"multipart/form-data": {"schema": {"type": "object", "required": ["files", "slots"], "properties": {
        "files": {"type": "array", "minItems": 30, "maxItems": 30, "items": {"type": "string", "format": "binary"}},
        "slots": {"type": "string"}}}}}}})
async def post(child_id: UUID, request: Request, background_tasks: BackgroundTasks,
               user: CurrentUser = Depends(current_user)):
    await run_in_threadpool(rules.operate, user, child_id)
    async def stream():
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_BODY:
                raise MultiPartException("body limit")
            yield chunk
    try:
        form = await MemoryParser(request.headers, stream(), max_files=30, max_fields=1, max_part_size=8192).parse()
        try:
            files = form.getlist("files")
            if set(form) != {"files", "slots"} or any(not hasattr(f, "read") for f in files):
                raise ValueError()
            images = [await f.read(rules.MAX_BYTES + 1) for f in files]
            slots = await run_in_threadpool(rules.validate, json.loads(form["slots"]), images)
        finally:
            await form.close()
    except (MultiPartException, ValueError, TypeError):
        raise ApiError(422, "VALIDATION_FAILED", field="files") from None
    token, consent = await run_in_threadpool(rules.operate, user, child_id, "start")
    background_tasks.add_task(rules.run, user, child_id, token, consent, slots, images)
    return {"status": "processing"}
