"""예약 담임이 상담 음성을 올리고 기록을 확인해요."""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.schemas.common import errors
from app.api.schemas.consultation_notes import (ConsultationNoteEdit, ConsultationNoteOut, RecordingStatusIn,
                                                RecordingStatusOut)
from app.core import consultation_notes as notes, jobs
from app.core.access_log import mark
from app.core.auth import CurrentUser, current_user
from app.core.constants import MAX_AUDIO_BYTES

router = APIRouter(tags=["상담 기록"])


@router.post("/consultations/{booking_id}/recordings", status_code=202, response_model=ConsultationNoteOut,
             responses=errors(401, 403, 404, 409, 422), summary="상담 음성 분석 접수 (FR-18)",
             description="mp3·m4a·wav·webm 음성 1개. 화상 상담 중 녹음한 것은 화면이 webm(크롬·안드로이드)이나 m4a(사파리)로 올려요. "
                         "초안이 있는 상담에 다시 올리면 앞 대본에 이어 붙여 요약을 다시 만들어요")
async def recording(booking_id: UUID, background_tasks: BackgroundTasks,
                    file: list[UploadFile] = File(..., min_length=1, max_length=1),
                    user: CurrentUser = Depends(current_user)):
    try:
        data = await file[0].read(MAX_AUDIO_BYTES+1)
        result = await run_in_threadpool(notes.upload, user, booking_id, data)
    finally:
        for audio in file:
            await audio.close()
    await run_in_threadpool(jobs.dispatch, "consultation_note", result["id"], background_tasks)
    return result


@router.post("/consultations/{booking_id}/recording-status", response_model=RecordingStatusOut,
             responses=errors(401, 403, 404, 409, 422), summary="상담 녹음 시작·멈춤 알림 (FR-18)")
def recording_status(booking_id: UUID, body: RecordingStatusIn, user: CurrentUser = Depends(current_user)):
    return notes.set_recording(user, booking_id, body.recording)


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
