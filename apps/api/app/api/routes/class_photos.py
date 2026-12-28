"""93~98·147번 API: 교사 사진 정리·얼굴 확인·공개와 내 아이 사진이에요."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from app import backend
from app.api.routes.feed import OpenPhotoResponse, uploads
from app.api.schemas.class_photos import (
    AssignmentResult, FaceAssignment, NoChildrenConfirmation, PhotoChildren, PhotoDay, PhotoList, PublishPhotos,
)
from app.api.schemas.common import errors
from app.core import class_photos as rules, jobs, media
from app.core.access_log import mark, viewed
from app.core.auth import CurrentUser, current_user, require_roles
from app.core.consents import require_complete
from app.core.constants import MAX_PHOTO_BYTES, MAX_CLASS_PHOTOS
from app.core.errors import ApiError
from app.modules.photos import audit

router = APIRouter(tags=["교사 사진 정리"])
file_router = APIRouter(tags=["교사 사진 정리"])
MAX_BODY = MAX_CLASS_PHOTOS * MAX_PHOTO_BYTES + 1024 * 1024


@router.post("/classrooms/{classroom_id}/class-photos", status_code=201, response_model=PhotoList,
             responses=errors(401, 403, 404, 413, 422), openapi_extra={"requestBody": {"required": True, "content": {
                 "multipart/form-data": {"schema": {"type": "object", "required": ["files"], "properties": {
                     "files": {"type": "array", "minItems": 1, "maxItems": MAX_CLASS_PHOTOS,
                               "items": {"type": "string", "format": "binary"}}}}}}}})
@audit.upload("class")
async def upload(classroom_id: UUID, taken_on: date, request: Request, background_tasks: BackgroundTasks,
                 user: CurrentUser = Depends(require_roles("teacher", "director"))):
    """파일 오류는 details.filename·problem으로 알려요. 하나라도 실패하면 묶음 전체를 저장하지 않아요."""
    await run_in_threadpool(backend.class_photos.check_access, user, classroom_id)
    await run_in_threadpool(require_complete, user)
    received = 0
    try:
        if int(request.headers.get("content-length", "0")) > MAX_BODY:
            raise ApiError(413, "VALIDATION_FAILED", field="files")
    except ValueError:
        raise ApiError(422, "VALIDATION_FAILED", field="Content-Length") from None

    async def receive():
        nonlocal received
        message = await request.receive()
        received += len(message.get("body", b""))
        if received > MAX_BODY:
            raise MultiPartException("Upload body too large")
        return message

    try:
        async with Request(request.scope, receive).form(max_files=MAX_CLASS_PHOTOS, max_fields=0) as form:
            files = form.getlist("files")
            audit.files(request, files)
            if not 1 <= len(files) <= MAX_CLASS_PHOTOS or any(not hasattr(f, "file") for f in files):
                raise ApiError(422, "VALIDATION_FAILED", field="files")
            data = []
            for file in files:
                try:
                    batch = await run_in_threadpool(uploads, [file], "[]", MAX_CLASS_PHOTOS)
                    await run_in_threadpool(rules.validate_image, batch[0][0])
                    data.extend(batch)
                except ApiError as exc:
                    exc.details.update(filename=file.filename, problem=exc.details.get("problem") or exc.message)
                    raise
            items = await run_in_threadpool(backend.class_photos.create, user, classroom_id, taken_on, data)
    except HTTPException:
        raise ApiError(413 if received > MAX_BODY else 422, "VALIDATION_FAILED", field="files") from None
    for photo in items:
        if backend.class_photos.__name__.startswith("app.mock."):
            background_tasks.add_task(backend.class_photos.run, photo["id"])
        else:
            await run_in_threadpool(jobs.dispatch, "class_photo", photo["id"], background_tasks)
    return {"items": items}


@router.get("/classrooms/{classroom_id}/class-photos", response_model=PhotoDay, responses=errors(401, 403, 404, 422))
def day(classroom_id: UUID, taken_on: date, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return viewed("class_photo_list", backend.class_photos.day(user, classroom_id, taken_on))


@router.patch("/class-photos/{photo_id}/faces/{face_id}", response_model=AssignmentResult,
              responses=errors(401, 403, 404, 409, 422))
def assign(photo_id: UUID, face_id: UUID, body: FaceAssignment,
           user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return backend.class_photos.assign(user, photo_id, face_id, body.child_id)


@router.put("/class-photos/{photo_id}/no-children", status_code=204, responses=errors(401, 403, 404, 409, 422))
def confirm_no_children(photo_id: UUID, body: NoChildrenConfirmation,
                        user: CurrentUser = Depends(require_roles("teacher"))):
    """얼굴을 찾지 못한 사진에 아이가 없음을 교사가 확인하거나 취소해요."""
    require_complete(user)
    backend.class_photos.confirm_no_children(user, photo_id, body.confirmed)


@router.put("/class-photos/{photo_id}/children", status_code=204, responses=errors(401, 403, 404, 409, 422))
def set_children(photo_id: UUID, body: PhotoChildren, user: CurrentUser = Depends(require_roles("teacher"))):
    """얼굴을 찾지 못한 사진에 선생님이 고른 아이를 붙이거나(빈 목록이면) 떼요. 그 아이 가정에 보낼 수 있어요."""
    require_complete(user)
    backend.class_photos.set_children(user, photo_id, body.child_ids)


@router.post("/classrooms/{classroom_id}/class-photos/publish", response_model=PublishPhotos,
             responses=errors(401, 403, 404, 409, 422))
def publish(classroom_id: UUID, taken_on: date, body: PublishPhotos,
            user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return backend.class_photos.publish(user, classroom_id, taken_on, body.photo_ids)


@router.delete("/class-photos/{photo_id}", status_code=204, responses=errors(401, 403, 404, 422))
def remove(photo_id: UUID, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    """보낸 사진도 한 장씩 내려요. 가정 앨범·원본·알림장 대표 사진에서 함께 빠지고, 알림장 글은 그대로예요."""
    backend.class_photos.remove(user, photo_id)


@router.get("/class-photos", response_model=PhotoList, responses=errors(401, 403))
def parent_photos(user: CurrentUser = Depends(require_roles("parent"))):
    return viewed("class_photo_list", backend.class_photos.parent_list(user))


@file_router.get("/class-photos/{photo_id}/file", response_class=StreamingResponse, responses=errors(401, 403, 404, 422))
def file(photo_id: UUID, user: CurrentUser = Depends(current_user)):
    mark(resource="class_photo")
    photo = backend.class_photos.file(user, photo_id)
    mark(result="missing")
    try:
        handle = media.path(photo["storage_path"]).open("rb")
    except FileNotFoundError:
        raise ApiError(404, "NOT_FOUND") from None
    return OpenPhotoResponse(handle, photo)
