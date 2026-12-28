"""두 저장소가 같은 업로드·초안·확정 규칙을 써요."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

from pydantic import ValidationError

from agents import consultations as analysis
from agents.guardrails.injection import hide_suspicious
from agents.guardrails.sensitive import mask_sensitive
from app.api.schemas.consultation_notes import ConsultationContent, ConsultationNoteOut
from app.core import media
from app.core.config import settings
from app.core.consents import complete, require_complete
from app.core.constants import CONSULTATION_DRAFT_KEEP_DAYS, MAX_AUDIO_BYTES
from app.core.consultation_video import closes_at, opens_at, recording_since
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.consultations import audit

JOB_TIMEOUT = timedelta(minutes=5)
NO_SUMMARY = "받아쓰기는 마쳤는데 요약을 만들지 못했어요. 받아쓴 글을 보고 직접 적거나, 녹음을 다시 올려 주세요."
MORE_FAILED = "이어 녹음한 뒷부분을 정리하지 못했어요. 앞부분 기록은 그대로 있어요. 뒷부분은 직접 적어 주세요."
MORE_NO_SUMMARY = "이어 녹음한 뒷부분은 받아쓰기만 됐어요. 받아쓴 글을 보고 요약에 더해 주세요."
QUEUE_FAILED = "분석 작업을 전달하지 못했어요. 음성을 다시 올려 주세요."


class SummaryFailed(Exception):
    """받아쓴 글은 남아 있고 요약만 못 만들었어요. 대화가 로그에 남지 않게 글은 메시지에 넣지 않아요."""

    def __init__(self, transcript):
        super().__init__("요약 실패")
        self.saved = dict(status="failed", ai_original={"transcript": transcript, "content": None}, content=None,
                          failure_reason=NO_SUMMARY)


def _front(note):
    """AI가 만든 앞부분이에요. 서버 안에만 두는 표시 둘은 빼요. adding은 뒷부분을 정리하는 단계(pending·processing)이고,
    heard는 마지막에 이어 올린 음성이 대본에 이미 들어갔는지예요. 첫 녹음뿐인 기록에는 heard가 없어요."""
    return {key: value for key, value in (note.get("ai_original") or {}).items() if key not in ("adding", "heard")}


def _heard(note):
    return (note.get("ai_original") or {}).get("heard")


def _adding(note):
    """뒷부분을 정리하는 단계예요. 5분을 넘기면 멈춘 것으로 보고 앞부분 초안을 다시 열어요."""
    step = (note["ai_original"] or {}).get("adding")
    return step if step and note["updated_at"] >= datetime.now(KST)-JOB_TIMEOUT else None


def _out(note):
    shown = dict(note, ai_original=_front(note) or None)
    if step := _adding(note):
        shown["status"] = step
    elif "adding" in (note["ai_original"] or {}):
        shown["failure_reason"] = MORE_FAILED
    # failure_reason에는 예외 이름도 들어가요. 서버가 정해 둔 문장일 때만 그대로 보여 주고, 아니면 남은 결과로 안내해요.
    if shown.get("failure_reason") and shown["status"] in ("failed", "draft"):
        if shown["failure_reason"] in public_reasons():
            shown["failure_message"] = shown["failure_reason"]
        elif shown.get("content"):
            shown["failure_message"] = MORE_NO_SUMMARY if _heard(note) else MORE_FAILED
        elif (shown["ai_original"] or {}).get("transcript"):
            shown["failure_message"] = NO_SUMMARY
        else:
            shown["failure_message"] = "녹음을 정리하지 못했어요. 녹음 파일을 확인한 뒤 다시 올려 주세요."
    return ConsultationNoteOut.model_validate(shown).model_dump()


def _require_open(note):
    """확정한 기록과 담임이 고친 초안은 AI가 덮지 않게 이어 녹음을 받지 않아요."""
    if note["status"] == "confirmed":
        problem = "이미 확정한 상담 기록이라 더 녹음할 수 없어요."
    elif note["status"] == "draft" and note["content"] != note["ai_original"]["content"]:
        problem = "선생님이 고친 기록이 있어서 녹음을 이어 붙일 수 없어요."
    else:
        return
    raise ApiError(409, "INVALID_TRANSITION", problem=problem)


def _same_audio(name, data):
    path = media.path(name) if name else None
    return bool(path and path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data)


def inspect(data):
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise ApiError(422, "VALIDATION_FAILED", field="file", problem="음성은 비어 있지 않은 25MB 이하 파일이어야 해요.")
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 0xe0 == 0xe0):
        extension = "mp3"
    elif len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"M4A ", b"isom", b"mp42", b"mp41", b"iso5", b"iso6"):
        extension = "m4a"  # 사파리·아이폰 화상 녹음(audio/mp4)도 이 묶음이에요.
    elif data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        extension = "wav"
    elif data.startswith(b"\x1a\x45\xdf\xa3"):
        extension = "webm"  # 크롬·안드로이드 화상 녹음(audio/webm;codecs=opus)
    else:
        raise ApiError(422, "VALIDATION_FAILED", field="file", problem="mp3·m4a·wav·webm 음성만 올려 주세요.")
    return {"extension": extension}


def _repo():
    from app import backend
    return backend.consultation_notes


def consent_problem(guardian, is_complete, action="상담 녹음을 올릴"):
    """업로드·녹음 시작·대본 입력과 분석 직전이 같은 이유로 보호자 동의를 확인해요."""
    if guardian is None:
        return f"보호자가 AI 처리에 동의해야 {action} 수 있어요."
    if not is_complete(guardian):
        return f"보호자가 필수 항목을 모두 확인·동의해야 {action} 수 있어요."
    return None


def public_reasons():
    """담임에게 그대로 보여 줘도 되는 문장이에요. 모두 이 서버가 정해 둔 말이라 대화나 오류 이름이 섞이지 않아요."""
    return {NO_SUMMARY, MORE_FAILED, MORE_NO_SUMMARY, QUEUE_FAILED, analysis.STUB_AUDIO_ERROR,
            consent_problem(None, complete), consent_problem("guardian", lambda _: False)}


def require_transcript_consent(guardians, is_complete=complete):
    """대본에는 예약이 없어 신청 보호자 대신 그 아이의 보호자를 봐요. 한 명이라도 동의를 마쳤으면 받아요."""
    guardian = next(filter(is_complete, guardians), guardians[0] if guardians else None)
    if problem := consent_problem(guardian, is_complete, "상담 대본을 넣을"):
        raise ApiError(422, "VALIDATION_FAILED", field="child_id", problem=problem)


def _require_recordable(user, box):
    """녹음을 켤 때와 음성을 올릴 때의 같은 조건이에요."""
    require_complete(user)
    if box["booking"]["status"] != "confirmed":
        raise ApiError(409, "INVALID_TRANSITION")  # 끝났거나 취소된 상담에는 새 음성을 받지 않아요.
    problem = consent_problem(box["guardian"] if box["guardian_ai_consent"] else None, complete)
    if problem:
        raise ApiError(422, "VALIDATION_FAILED", field="booking_id", problem=problem)


def set_recording(user, booking_id, recording):
    """담임이 녹음을 켜고 끈 것을 두 참여자 화면에 알려요. 켜는 것은 화상 입장과 같은 시간에만,
    끄는 것은 시간이나 보호자 동의와 상관없이 돼요."""
    with _repo().edit(user, booking_id, for_upload=True) as box:
        booking, note, now = box["booking"], box["note"], datetime.now(KST)
        if recording:
            _require_recordable(user, box)
            if note:
                _require_open(note)
        if booking["status"] != "confirmed" or (recording and not opens_at(booking) <= now <= closes_at(booking)):
            raise ApiError(409, "INVALID_TRANSITION")
        since = recording_since(booking, now, note and note["created_at"])
        if recording != (since is not None):
            since = box["recording_started_at"] = now if recording else None
        return {"recording_started_at": since}


def upload(user, booking_id, data, _previous_flag=None):
    """이전 호출의 네 번째 인자는 무시하고 예약 담임과 현재 동의로만 판단해요."""
    saved, previous = None, None
    try:
        with _repo().edit(user, booking_id, for_upload=True) as box:
            _require_recordable(user, box)
            old, now, more = box["note"], datetime.now(KST), False
            if old:
                same = _same_audio(old["audio_path"], data)
                if same and old["status"] == "draft" and _heard(old) is not False:  # 대본에 못 들어간 음성은 다시 해요.
                    raise ApiError(409, "INVALID_TRANSITION", uploaded=True, problem="이미 올린 녹음이에요.")
                _require_open(old)
                if _adding(old) or (old["status"] in ("pending", "processing") and old["updated_at"] >= now-JOB_TIMEOUT):
                    raise ApiError(409, "INVALID_TRANSITION", uploaded=same,
                                   problem="앞에 올린 녹음을 정리하고 있어요. 끝난 뒤에 올려 주세요.")
                # 첫 녹음을 같은 음성으로 다시 해 보면 바꿔요. 이어 올린 음성을 다시 해 보면 앞 대본은 그대로 둬요.
                more = bool(_front(old).get("transcript")) and (not same or _heard(old) is not None)
            metadata = inspect(data)
            saved = media.save(data, metadata, file_id=f"consultations/{uuid4()}", mock=_repo().is_mock)
            if more:
                # 앞 대본·요약은 그대로 두고 새 음성만 받아써요. 끝나면 앞뒤를 이어 요약을 다시 만들어요.
                box["note"] = dict(old, audio_path=saved, updated_at=now, ai_original=dict(
                    _front(old), adding="pending", heard=same and _heard(old)))
                if box["booking"]["recording_started_at"]:
                    box["recording_started_at"] = None
            else:
                box["note"] = {"id": uuid4(), "org_id": user.org_id, "booking_id": booking_id,
                               "created_by": user.id, "status": "pending", "audio_path": saved,
                               "ai_original": None, "content": None, "failure_reason": None,
                               "created_at": now, "updated_at": now, "confirmed_at": None, "confirmed_by": None}
            result = _out(box["note"])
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
        return _out(box["note"])


def update(user, booking_id, body):
    content = body.content.model_dump(mode="json")
    cleanup = None
    with _repo().edit(user, booking_id) as box:
        note = box["note"]
        if note is None:
            raise ApiError(404, "NOT_FOUND")
        if note["status"] == "confirmed" and body.confirm and content == note["content"]:
            cleanup = note["audio_path"]
        elif note["status"] != "draft" and not (
                # 요약만 실패한 기록은 담임이 받아쓴 글을 보고 직접 적어요.
                note["status"] == "failed" and (note["ai_original"] or {}).get("transcript")):
            raise ApiError(409, "INVALID_TRANSITION")
        elif _adding(note):
            raise ApiError(409, "INVALID_TRANSITION", problem="이어 녹음한 뒷부분을 정리하고 있어요. 끝난 뒤에 고쳐 주세요.")
        else:
            note.update(status="draft", content=content, failure_reason=None,
                        ai_original={key: value for key, value in note["ai_original"].items() if key != "adding"})
            if body.confirm:
                cleanup = note["audio_path"]
                note.update(status="confirmed", confirmed_at=datetime.now(KST), confirmed_by=user.id)
            note["updated_at"] = datetime.now(KST)
        result = _out(note)
    if cleanup:
        # 확정을 먼저 커밋해요. 삭제 실패 뒤에도 같은 확정 요청으로 다시 지울 수 있어요.
        media.remove(cleanup)
        with _repo().edit(user, booking_id) as box:
            box["note"]["audio_path"] = None
    return result


def analyze(note, *, check_injection=False):
    """담임이 올린 음성 한 건만 사용한다. 저장소 잠금 밖에서 호출한다."""
    stub = settings.consultation_analyzer == "stub"
    who = note.get("who") or {}
    # 녹음은 상담 다음 날에도 올릴 수 있어요. '내일' 같은 말은 올린 날이 아니라 예약된 상담 날로 읽어요.
    uploaded = note["created_at"].astimezone(KST).date()
    day = min(uploaded, who.get("event_day") or uploaded)
    front = _front(note).get("transcript")
    if _heard(note):
        transcript = front  # 받아쓰기까지 된 음성이라 쌓인 대본으로 요약만 다시 만들어요.
    else:
        with audit.model_run(note, "transcribe"):
            transcript = mask_sensitive(analysis.transcribe(media.path(note["audio_path"]), stub=stub))
        if not transcript.strip():
            raise ValueError("빈 받아쓰기예요.")
        if front:
            transcript = f"{front}\n{transcript}"
    # 지시로 보이는 문장은 모델에 보내는 글에서만 가려요. 담임에게는 받아쓴 글을 그대로 보여요.
    readable = hide_suspicious(transcript) if check_injection else transcript
    try:
        if not readable.strip("■ \n"):
            raise ValueError("요약할 글이 남지 않았어요.")
        with audit.model_run(note, "summary"):
            content = _summary(note, readable, stub=stub, day=day, who=who)
    except Exception as error:
        if stub and error.args == (analysis.STUB_AUDIO_ERROR,):
            raise
        raise SummaryFailed(transcript) from error
    original = {"transcript": transcript, "content": content}
    if readable != transcript:
        original["partly_hidden"] = True
    return dict(ai_original=original, content=content)


def _summary(note, transcript, *, stub, day, who):
    """모델이 칸을 하나 틀리게 채우는 일은 다시 쓰면 대개 풀려서, 형식이 틀렸을 때만 한 번 더 써요."""
    # 글로 붙여 넣은 대본 길(preparation.text_draft)처럼 다른 아이 이름은 모델에 보내기 전에 가려요.
    names = _repo().other_child_names(note)
    for last in (False, True):
        try:
            return ConsultationContent.model_validate(analysis.summarize(
                transcript, stub=stub, day=day, who=who, names=names)).model_dump(mode="json")
        except ValidationError:
            if last:
                raise


def _failed(note, reason, **saved):
    """이어 녹음한 뒷부분에서 실패하면 앞부분 대본과 요약은 그대로 둬요."""
    front, content = _front(note), note.get("content")
    if front:
        saved["heard"] = "transcript" in saved or _heard(note)
    return dict(status="draft" if content else "failed", ai_original={**front, **saved} or None, content=content,
                failure_reason=reason)


def run(note_id):
    repo = _repo()
    note = repo.claim(UUID(str(note_id)))
    if note is None:
        return
    # 업로드 뒤 보호자가 동의를 거둘 수 있어 모델에 보내기 직전에 지금 동의를 다시 읽어요.
    problem = consent_problem(repo.guardian_of(note), complete)
    if problem:
        repo.finish(note, **_failed(note, problem))
        return
    try:
        repo.finish(note, status="draft", **analyze(note, check_injection=True), failure_reason=None)
    except SummaryFailed as error:
        repo.finish(note, **_failed(note, MORE_NO_SUMMARY if note.get("content") else NO_SUMMARY,
                                    transcript=error.saved["ai_original"]["transcript"],
                                    content=_front(note).get("content")))
    except Exception as error:
        # 모델·파일 오류 본문에는 대화나 키가 들어갈 수 있어 종류만 남겨요.
        reason = f"음성 분석 실패: {type(error).__name__}. 음성을 다시 올려 주세요."
        if (settings.consultation_analyzer == "stub" and isinstance(error, ValueError)
                and error.args == (analysis.STUB_AUDIO_ERROR,)):
            reason = analysis.STUB_AUDIO_ERROR
        repo.finish(note, **_failed(note, MORE_FAILED if _front(note) else reason))


def expire_unconfirmed():
    """확정하지 않은 상담은 올린 지 7일 뒤 음성·받아쓴 글·초안을 지워요. 담임은 음성을 다시 올릴 수 있어요."""
    names = _repo().expire(timedelta(days=CONSULTATION_DRAFT_KEEP_DAYS))
    media.remove_files(names)
    return len(names)


def queue_failed(note_id):
    repo = _repo()
    if note := repo.claim(UUID(str(note_id))):
        repo.finish(note, **_failed(note, MORE_FAILED if _front(note) else QUEUE_FAILED))
