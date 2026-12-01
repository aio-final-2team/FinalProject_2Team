"""78~83번 API: 교사 사진 정리·얼굴 확인·공개와 내 아이 사진이에요."""

from datetime import date
import json
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from app import backend
from app.api.routes.feed import OpenPhotoResponse, uploads
from app.api.schemas.class_photos import (ActivitySuggestionIn, ActivitySuggestionOut, AssignmentResult,
                                          FaceAssignment, PhotoDay, PhotoList, PublishPhotos)
from app.api.schemas.common import errors
from app.core import class_photos as rules, jobs, media
from app.core.auth import CurrentUser, current_user, require_roles
from app.core.consents import require_complete
from app.core.constants import MAX_PHOTO_BYTES, MAX_CLASS_PHOTOS
from app.core.errors import ApiError
from agents.llm import ModelError, OpenAIModel

router = APIRouter(tags=["교사 사진 정리"])
MAX_BODY = MAX_CLASS_PHOTOS * MAX_PHOTO_BYTES + 1024 * 1024


@router.post("/classrooms/{classroom_id}/class-photos", status_code=201, response_model=PhotoList,
             responses=errors(401, 403, 404, 413, 422), openapi_extra={"requestBody": {"required": True, "content": {
                 "multipart/form-data": {"schema": {"type": "object", "required": ["files"], "properties": {
                     "files": {"type": "array", "minItems": 1, "maxItems": MAX_CLASS_PHOTOS,
                               "items": {"type": "string", "format": "binary"}}}}}}}})
async def upload(classroom_id: UUID, taken_on: date, request: Request, background_tasks: BackgroundTasks,
                 user: CurrentUser = Depends(require_roles("teacher", "director"))):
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
            if not 1 <= len(files) <= MAX_CLASS_PHOTOS or any(not hasattr(f, "file") for f in files):
                raise ApiError(422, "VALIDATION_FAILED", field="files")
            data = await run_in_threadpool(uploads, files, "[]", MAX_CLASS_PHOTOS)
            for image, _, _ in data:
                await run_in_threadpool(rules.validate_image, image)
            items = await run_in_threadpool(backend.class_photos.create, user, classroom_id, taken_on, data)
    except HTTPException:
        raise ApiError(413 if received > MAX_BODY else 422, "VALIDATION_FAILED", field="files") from None
    for photo in items:
        if backend.class_photos.__name__.startswith("app.mock."):
            background_tasks.add_task(backend.class_photos.run, photo["id"])
        else:
            jobs.dispatch("class_photo", photo["id"], background_tasks)
    return {"items": items}


@router.get("/classrooms/{classroom_id}/class-photos", response_model=PhotoDay, responses=errors(401, 403, 404, 422))
def day(classroom_id: UUID, taken_on: date, user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return backend.class_photos.day(user, classroom_id, taken_on)


@router.patch("/class-photos/{photo_id}/faces/{face_id}", response_model=AssignmentResult,
              responses=errors(401, 403, 404, 409, 422))
def assign(photo_id: UUID, face_id: UUID, body: FaceAssignment,
           user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return backend.class_photos.assign(user, photo_id, face_id, body.child_id)


@router.post("/classrooms/{classroom_id}/class-photos/publish", response_model=PublishPhotos,
             responses=errors(401, 403, 404, 409, 422))
def publish(classroom_id: UUID, taken_on: date, body: PublishPhotos,
            user: CurrentUser = Depends(require_roles("teacher", "director"))):
    return backend.class_photos.publish(user, classroom_id, taken_on, body.photo_ids)


@router.post("/classrooms/{classroom_id}/class-photos/activity-suggestion", response_model=ActivitySuggestionOut,
             responses=errors(401, 403, 404, 422, 503))
def activity_suggestion(classroom_id: UUID, body: ActivitySuggestionIn,
                        user: CurrentUser = Depends(require_roles("teacher"))):
    """사진은 교사가 확인한 참조로만 쓴다. 활동 사실은 교사의 글에서만 가져온다."""
    require_complete(user)
    items = backend.class_photos.day(user, classroom_id, body.taken_on)["items"]
    allowed = {item["id"] for item in items if item["status"] in ("ready", "published")}
    if len(set(body.photo_ids)) != len(body.photo_ids) or not set(body.photo_ids) <= allowed:
        raise ApiError(422, "VALIDATION_FAILED", field="photo_ids")
    system = ("당신은 유치원 교사의 활동 기록 문장을 다듬습니다. JSON {\"text\":\"...\"}만 답하세요. "
              "교사가 쓴 활동·관찰 사실만 사용하고 새 활동, 감정, 발달 평가, 아이 이름을 만들지 마세요. "
              "사진은 얼굴 분류만 확인됐으며 활동 내용은 판별되지 않았습니다. 사진에서 활동을 추측하지 마세요. "
              "짧고 자연스러운 한국어 알림장 문장으로 쓰세요.")
    prompt = json.dumps({"teacher_activity": body.teacher_activity, "observation": body.observation,
                         "reviewed_photo_count": len(body.photo_ids)}, ensure_ascii=False)
    try:
        answer = OpenAIModel("DOCUMENT").json(system, prompt)
    except ModelError as error:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
    text = answer.get("text") if isinstance(answer, dict) else None
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE")
    return {"text": text.strip(), "photo_ids": body.photo_ids, "source": "teacher_record"}


@router.get("/class-photos", response_model=PhotoList, responses=errors(401, 403))
def parent_photos(user: CurrentUser = Depends(require_roles("parent"))):
    return backend.class_photos.parent_list(user)


@router.get("/class-photos/{photo_id}/file", response_class=StreamingResponse, responses=errors(401, 403, 404, 422))
def file(photo_id: UUID, user: CurrentUser = Depends(current_user)):
    photo = backend.class_photos.file(user, photo_id)
    try:
        handle = media.path(photo["storage_path"]).open("rb")
    except FileNotFoundError:
        raise ApiError(404, "NOT_FOUND") from None
    return OpenPhotoResponse(handle, photo)
