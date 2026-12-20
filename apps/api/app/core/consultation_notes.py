"""두 저장소가 같은 업로드·초안·확정 규칙을 써요."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from app.core.sensitive_temp import directory
from uuid import UUID, uuid4

from agents import consultations as analysis
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_sensitive
from app.api.schemas.consultation_notes import ConsultationContent, ConsultationNoteOut
from app.core import media
from app.core.config import settings
from app.core.constants import CONSULTATION_DRAFT_KEEP_DAYS, MAX_AUDIO_BYTES
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.consultations import audit

JOB_TIMEOUT = timedelta(minutes=5)


def inspect(data):
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise ApiError(422, "VALIDATION_FAILED", field="file", problem="음성은 비어 있지 않은 25MB 이하 파일이어야 해요.")
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 0xe0 == 0xe0):
        extension = "mp3"
    elif len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"M4A ", b"isom", b"mp42"):
        extension = "m4a"
    elif data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        extension = "wav"
    else:
        raise ApiError(422, "VALIDATION_FAILED", field="file", problem="mp3·m4a·wav 가상 음성만 올려 주세요.")
    return {"extension": extension}


def _repo():
    from app import backend
    return backend.consultation_notes


def upload(user, booking_id, data, virtual):
    saved, previous = None, None
    try:
        with _repo().edit(user, booking_id) as box:
            if virtual is not True:
                raise ApiError(422, "VALIDATION_FAILED", field="virtual", problem="가상 음성임을 확인해 주세요. 실제 녹음은 올릴 수 없어요.")
            old = box["note"]
            if old and old["status"] != "failed" and not (
                old["status"] in ("pending", "processing") and old["updated_at"] < datetime.now(KST)-JOB_TIMEOUT
            ):
                raise ApiError(409, "INVALID_TRANSITION")
            metadata = inspect(data)
            if analysis.registered(data) is None:
                raise ApiError(422, "VALIDATION_FAILED", field="file",
                               problem="등록된 가상 상담 음성만 올릴 수 있어요. 실제 녹음은 받지 않아요.")
            saved = media.save(data, metadata, field="media.consultation_audio", file_id=f"consultations/{uuid4()}", mock=_repo().is_mock)
            now = datetime.now(KST)
            box["note"] = {"id": uuid4(), "org_id": user.org_id, "booking_id": booking_id,
                           "created_by": user.id, "status": "pending", "audio_path": saved,
                           "ai_original": None, "content": None, "failure_reason": None,
                           "created_at": now, "updated_at": now, "confirmed_at": None, "confirmed_by": None}
            result = ConsultationNoteOut.model_validate(box["note"]).model_dump()
            previous = old["audio_path"] if old else None
    except Exception:
        if saved:
            media.remove(saved)
        raise
    if previous:
        media.remove(previous)
    return result


def detail(user, booking_id):
    with _repo().edit(user, booking_id) as box:
        if box["note"] is None:
            raise ApiError(404, "NOT_FOUND")
        return ConsultationNoteOut.model_validate(box["note"]).model_dump()


def update(user, booking_id, body):
    content = body.content.model_dump(mode="json")
    cleanup = None
    with _repo().edit(user, booking_id) as box:
        note = box["note"]
        if note is None:
            raise ApiError(404, "NOT_FOUND")
        if note["status"] == "confirmed" and body.confirm and content == note["content"]:
            cleanup = note["audio_path"]
        elif note["status"] != "draft":
            raise ApiError(409, "INVALID_TRANSITION")
        else:
            note["content"] = content
            if body.confirm:
                cleanup = note["audio_path"]
                note.update(status="confirmed", confirmed_at=datetime.now(KST), confirmed_by=user.id)
            note["updated_at"] = datetime.now(KST)
        result = ConsultationNoteOut.model_validate(note).model_dump()
    if cleanup:
        # 확정을 먼저 커밋해요. 삭제 실패 뒤에도 같은 확정 요청으로 다시 지울 수 있어요.
        media.remove(cleanup)
        with _repo().edit(user, booking_id) as box:
            box["note"]["audio_path"] = None
    return result


def analyze(note, *, check_injection=False):
    """담임이 올린 음성 한 건만 사용한다. 저장소 잠금 밖에서 호출한다."""
    stub = settings.consultation_analyzer == "stub"
    with TemporaryDirectory(prefix="yc-audio-", dir=directory()) as folder:
        audio = Path(folder) / ("audio" + Path(note["audio_path"]).suffix)
        audio.write_bytes(media.read(note["audio_path"], field="media.consultation_audio"))
        with audit.model_run(note, "transcribe"):
            transcript = mask_sensitive(analysis.transcribe(audio, stub=stub))
    if not transcript.strip():
        raise ValueError("빈 받아쓰기예요.")
    if check_injection and suspicious_chunk(transcript):
        raise ValueError("대본 확인이 필요해요.")
    with audit.model_run(note, "summary"):
        content = ConsultationContent.model_validate(analysis.summarize(
            transcript, stub=stub, day=note["created_at"].astimezone(KST).date())).model_dump(mode="json")
    return dict(ai_original={"transcript": transcript, "content": content}, content=content)


def run(note_id):
    repo = _repo()
    note = repo.claim(UUID(str(note_id)))
    if note is None:
        return
    try:
        repo.finish(note["id"], status="draft", **analyze(note), failure_reason=None)
    except Exception as error:
        # 모델·파일 오류 본문에는 대화나 키가 들어갈 수 있어 종류만 남겨요.
        repo.finish(note["id"], status="failed", ai_original=None, content=None,
                    failure_reason=f"음성 분석 실패: {type(error).__name__}. 가상 음성을 다시 올려 주세요.")


def expire_unconfirmed():
    """확정하지 않은 상담은 올린 지 7일 뒤 음성·받아쓴 글·초안을 지워요. 담임은 음성을 다시 올릴 수 있어요."""
    names = _repo().expire(timedelta(days=CONSULTATION_DRAFT_KEEP_DAYS))
    media.remove_files(names)
    return len(names)


def queue_failed(note_id):
    _repo().finish(UUID(str(note_id)), status="failed", ai_original=None, content=None,
                   failure_reason="분석 작업을 전달하지 못했어요. 가상 음성을 다시 올려 주세요.", pending=True)
