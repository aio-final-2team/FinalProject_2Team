"""실제 녹음은 올릴 수 없어요. 가상 고정 음성으로만 상담 기록을 연습해요."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.schemas.common import errors
from app.api.schemas.consultation_notes import ConsultationNoteEdit, ConsultationNoteOut
from app.core import consultation_notes as notes, jobs
from app.core.access_log import mark
from app.core.auth import CurrentUser, current_user
from app.core.constants import MAX_AUDIO_BYTES

from app.core.sensitive_upload import SensitiveRoute

router = APIRouter(route_class=SensitiveRoute, tags=["상담 기록"])


@router.post("/consultations/{booking_id}/recordings", status_code=202, response_model=ConsultationNoteOut,
             responses=errors(401, 403, 404, 409, 422), summary="가상 상담 음성 분석 접수 (FR-18)",
             description="실제 녹음은 올릴 수 없어요. 가상 고정 음성 1개와 virtual=true 확인이 필요해요.")
async def recording(booking_id: UUID, background_tasks: BackgroundTasks,
                    file: list[UploadFile] = File(..., min_length=1, max_length=1), virtual: bool = Form(...),
                    user: CurrentUser = Depends(current_user)):
    try:
        data = await file[0].read(MAX_AUDIO_BYTES+1)
        result = await run_in_threadpool(notes.upload, user, booking_id, data, virtual)
    finally:
        for audio in file:
            await audio.close()
    await run_in_threadpool(jobs.dispatch, "consultation_note", result["id"], background_tasks)
    return result


@router.get("/consultations/{booking_id}/note", response_model=ConsultationNoteOut,
            responses=errors(401, 403, 404, 422), summary="담임 전용 상담 기록 조회 (FR-18)")
def note(booking_id: UUID, user: CurrentUser = Depends(current_user)):
    mark(resource="consultation_note")
    result = notes.detail(user, booking_id)
    mark(groups={"consultation_note": result["id"]})
    return result


@router.patch("/consultations/{booking_id}/note", response_model=ConsultationNoteOut,
              responses=errors(401, 403, 404, 409, 422), summary="상담 기록 수정·확정 (FR-18)")
def edit_note(booking_id: UUID, body: ConsultationNoteEdit, user: CurrentUser = Depends(current_user)):
    return notes.update(user, booking_id, body)
