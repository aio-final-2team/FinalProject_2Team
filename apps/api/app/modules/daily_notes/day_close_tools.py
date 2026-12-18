"""오늘 마무리 진행 AI의 교사·반·날짜 범위 실제 도구함."""

import json
import logging
from datetime import datetime
from time import monotonic
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from agents.llm import ModelError
from app.api.schemas.actions import NoteDraftIn
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.note_activities import ActivityItem, ActivitySuggestIn
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from app.modules.daily_notes import notes
from app.modules.photos import class_photos

log = logging.getLogger(__name__)
RETRYABLE_CODES = {"SAVE_FAILED", "UPSTREAM_UNAVAILABLE"}
TOOL_NAMES = {
    "photo_status",
    "suggest_activities",
    "start_drafts",
    "draft_status",
    "regenerate_drafts",
    "open_requests",
}
MESSAGES = {
    "SAVE_FAILED": "저장하지 못했어요. 다시 시도해 주세요.",
    "UPSTREAM_UNAVAILABLE": "잠시 뒤 다시 처리할게요.",
    "INVALID_STATE": "지금 단계에서는 할 수 없는 일이에요.",
    "INVALID_TOOL": "사용할 수 없는 도구예요.",
    "INTERNAL": "잠시 뒤 다시 시도해 주세요.",
}


def _only_sendable(ready):
    """어느 경로에서 준비된 사진이든 제안 직전에 현재 동의와 교사 확인을 대조해요."""
    from functools import wraps
    from app.core.note_activities import suggestion_consent

    @wraps(ready)
    def checked(self):
        ids = ready(self)
        if not ids:
            return []
        with transaction() as connection:
            faces, allowed = suggestion_consent(connection, self.user.org_id, self.classroom_id, ids)
        return [pid for pid in ids if allowed(pid, [f for f in faces if f["photo_id"] == pid])]

    return checked


class DayCloseToolbox:
    """모델이 범위 ID를 입력하지 못하도록 생성 때 실행 권한을 묶는다."""

    def __init__(self, user, classroom_id, date, background_tasks):
        self.user = user
        self.classroom_id = classroom_id
        self.date = date
        self.background_tasks = background_tasks

    def specs(self):
        return [
            {"name": "photo_status", "description": "그날 사진 수와 정리 상태를 읽는다"},
            {"name": "suggest_activities", "description": "정리가 끝난 사진으로 활동 글을 제안한다"},
            {"name": "start_drafts", "description": "확정 활동 글로 반 초안을 시작한다"},
            {"name": "draft_status", "description": "아이별 초안 상태와 실패 수를 읽는다"},
            {"name": "regenerate_drafts", "description": "그날 반 초안을 다시 만든다"},
            {"name": "open_requests", "description": "그날 미확인 투약 요청 수를 읽는다"},
        ]

    def snapshot(self):
        day = class_photos.day(self.user, self.classroom_id, self.date)
        photos = day["items"]
        photo_ids = [photo["id"] for photo in photos]
        ready_photo_ids = [photo["id"] for photo in photos if photo["status"] == "ready"]
        faces = [face for photo in photos for face in photo.get("faces", [])]
        processing = sum(photo["status"] == "processing" for photo in photos)
        oldest_processing = None
        if processing:
            with transaction() as connection:
                oldest_processing = connection.scalar(text("""
                    SELECT min(created_at) FROM class_photos
                    WHERE org_id=:org AND classroom_id=:class AND taken_on=:day AND status='processing'
                """), {"org": self.user.org_id, "class": self.classroom_id, "day": self.date})
        delay = 0
        if oldest_processing is not None:
            if oldest_processing.tzinfo is None:
                oldest_processing = oldest_processing.replace(tzinfo=KST)
            delay = max(0, int((datetime.now(KST) - oldest_processing).total_seconds() // 60))

        with transaction() as connection:
            counts = {status: 0 for status in ("draft", "needs_check", "ready", "sent")}
            note_rows = connection.execute(text("""
                SELECT n.status,n.open_checks FROM daily_notes n
                JOIN daily_note_inputs i ON (i.id,i.org_id)=(n.input_id,n.org_id)
                WHERE n.org_id=:org AND i.classroom_id=:class AND i.note_date=:day
            """), {"org": self.user.org_id, "class": self.classroom_id, "day": self.date}).mappings()
            failed_count = 0
            for row in note_rows:
                counts[row["status"]] = counts.get(row["status"], 0) + 1
                failed_count += sum(check.get("kind") == "draft_failed" for check in row["open_checks"])
            entry = connection.execute(text("""
                SELECT id,draft_status,child_memos,activity_items,activities FROM daily_note_inputs
                WHERE org_id=:org AND classroom_id=:class AND note_date=:day
            """), {"org": self.user.org_id, "class": self.classroom_id, "day": self.date}).mappings().one_or_none()
            children = connection.scalar(text("""
                SELECT count(*) FROM children WHERE org_id=:org AND classroom_id=:class
            """), {"org": self.user.org_id, "class": self.classroom_id})
            memo_count = connection.scalar(text("""
                SELECT count(*) FROM daily_records
                WHERE org_id=:org AND classroom_id=:class AND note_date=:day AND deleted_at IS NULL
            """), {"org": self.user.org_id, "class": self.classroom_id, "day": self.date})
            pending = notes.pending_medications(connection, self.user.org_id, self.date, self.classroom_id)

        input_status = entry["draft_status"] if entry else None
        if input_status == "failed":
            failed_count += max(0, int(children or 0) - sum(counts.values()))
        return {
            "photo_count": len(photo_ids),
            "ready_count": len(ready_photo_ids),
            "processing_count": processing,
            "blurry_count": sum(photo["status"] == "blurry" for photo in photos),
            "ambiguous_face_count": sum(face["decision"] == "ambiguous" for face in faces),
            "unknown_face_count": sum(face["decision"] == "unknown" for face in faces),
            "delay_minutes": delay,
            "has_input": entry is not None,
            "has_activity_input": bool(entry and (entry["activity_items"] or entry["activities"])),
            "suggestion_saved": bool(entry and (entry["activity_items"] or entry["activities"])),
            "input_status": input_status,
            "draft_states": counts,
            "draft_failed_count": failed_count,
            "sent_count": counts["sent"],
            "child_count": int(children or 0),
            "request_count": int(pending or 0),
            "memo_count": int(memo_count or 0) + (len(entry["child_memos"]) if entry else 0),
        }

    def call(self, name, *, activity_items=None):
        trace_id = active_trace_id.get() or str(uuid4())
        started = monotonic()
        try:
            if name not in TOOL_NAMES:
                raise ApiError(422, "INVALID_TOOL")
            data = self._execute(name, activity_items=activity_items)
            result = {"ok": True, "data": _safe_json(data), "trace_id": trace_id}
            action = "tool_called"
            code = None
        except Exception as error:  # noqa: BLE001 - 도구 실패는 계약 봉투로 돌려보낸다
            code, message, retryable = _error(error)
            result = {"ok": False, "error": {"code": code, "message": message,
                                                "retryable": retryable, "trace_id": trace_id}}
            data = {}
            action = "tool_failed"
        detail = {
            "tool": name,
            "ms": max(0, int((monotonic() - started) * 1000)),
            "trace_id": trace_id,
            "classroom_id": str(self.classroom_id),
            "date": self.date.isoformat() if hasattr(self.date, "isoformat") else str(self.date),
            "counts": _result_counts(_safe_json(data)),
        }
        if code:
            detail["code"] = code
        try:
            _record_event(user=self.user, action=action, detail=detail)
        except Exception as error:  # noqa: BLE001 - 이력 실패가 업무 처리를 되돌리면 안 된다
            log.warning("day close event write failed error_type=%s", type(error).__name__)
        return result

    @_only_sendable
    def _ready_photo_ids(self):
        day = class_photos.day(self.user, self.classroom_id, self.date)
        return [photo["id"] for photo in day["items"] if photo["status"] == "ready"]

    def _input_id(self):
        with transaction() as connection:
            return connection.scalar(text("""
                SELECT id FROM daily_note_inputs
                WHERE org_id=:org AND classroom_id=:class AND note_date=:day
            """), {"org": self.user.org_id, "class": self.classroom_id, "day": self.date})

    def _execute(self, name, *, activity_items=None):
        if name == "photo_status":
            snapshot = self.snapshot()
            return {key: snapshot[key] for key in (
                "photo_count", "ready_count", "processing_count", "blurry_count",
                "ambiguous_face_count", "unknown_face_count", "delay_minutes")}
        if name == "suggest_activities":
            ready_photo_ids = self._ready_photo_ids()
            if not ready_photo_ids:
                raise ApiError(409, "INVALID_STATE", MESSAGES["INVALID_STATE"])
            body = ActivitySuggestIn(note_date=self.date, photo_ids=ready_photo_ids)
            return notes.suggest_activities(self.user, self.classroom_id, body)
        if name == "start_drafts":
            if not activity_items:
                raise ApiError(409, "INVALID_STATE", "확정 활동이 없어 초안을 시작할 수 없어요.")
            confirmed = []
            for item in activity_items:
                parsed = ActivityItem.model_validate(item)
                confirmed.append(parsed.model_copy(update={"confirmed": True}))
            body = NoteDraftIn(classroom_id=self.classroom_id, note_date=self.date,
                               activity_items=confirmed, supplies="", child_memos=[])
            result, created = notes.draft(self.user, body, self.background_tasks)
            return {**_safe_json(result), "created": created}
        if name == "draft_status":
            snapshot = self.snapshot()
            return {key: snapshot[key] for key in (
                "has_input", "input_status", "draft_states", "draft_failed_count", "sent_count", "child_count")}
        if name == "regenerate_drafts":
            input_id = self._input_id()
            if not input_id:
                raise ApiError(404, "NOT_FOUND")
            return notes.regenerate(self.user, input_id, self.background_tasks)
        if name == "open_requests":
            snapshot = self.snapshot()
            return {"count": snapshot["request_count"], "medication_count": snapshot["request_count"]}
        raise ApiError(422, "INVALID_TOOL")


def _safe_json(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _safe_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _result_counts(data):
    if not isinstance(data, dict):
        return {}
    counts = {}
    for key, value in data.items():
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            counts[key] = value
        elif isinstance(value, list):
            counts[f"{key}_count"] = len(value)
        elif isinstance(value, dict) and all(isinstance(v, int) and not isinstance(v, bool) for v in value.values()):
            counts[key] = value
    return counts


def _error(error):
    if isinstance(error, ApiError):
        code = error.code
        return code, error.message, code in RETRYABLE_CODES
    if isinstance(error, SQLAlchemyError):
        return "SAVE_FAILED", MESSAGES["SAVE_FAILED"], True
    if isinstance(error, (ModelError, TimeoutError, ConnectionError)):
        return "UPSTREAM_UNAVAILABLE", MESSAGES["UPSTREAM_UNAVAILABLE"], True
    return "INTERNAL", MESSAGES["INTERNAL"], False


def _record_event(*, user, action, detail):
    with transaction() as connection:
        connection.execute(text("""
            INSERT INTO events(org_id,actor_type,actor_id,agent_name,action,detail)
            VALUES (:org,'user',:actor,'day_close',:action,CAST(:detail AS jsonb))
        """), {"org": user.org_id, "actor": user.id, "action": action,
               "detail": json.dumps(detail, ensure_ascii=False)})
