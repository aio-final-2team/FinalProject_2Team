"""알림장 활동 묶음의 공통 형식과 대표 사진 규칙이에요."""

import base64
from concurrent.futures import Future
from datetime import date, datetime
from difflib import SequenceMatcher
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Thread
from typing import Literal
from uuid import UUID, uuid4

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.api.schemas.base import BaseModel as InputModel

from agents import llm
from agents.graphs import note_audit
from agents.guardrails.sensitive import mask_sensitive
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST

ActivitySource = Literal["teacher_text", "daily_record", "photo", "teacher"]
# 확인 안 된 후보에 모델이 안내를 안 붙였을 때 쓰는 기본 안내예요. 선생님에게만 보이고 알림장에는 안 들어가요.
CHECK_NOTE = "사진에서 짐작한 활동이에요. 맞는지 확인해 주세요."


class ActivityItem(BaseModel):
    title: str = Field(min_length=1, max_length=50, pattern=r"\S")
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")
    sources: list[ActivitySource]
    confirmed: bool
    cover_photo_id: UUID | None = None
    photo_ids: list[UUID] = Field(default_factory=list)


def activities_text(items):
    # 학부모 "오늘 하루"에는 글만 들어가요. 제목은 선생님 후보 카드와 대표 사진 설명에만 써요(지혜님 결정 12/03).
    return "\n".join(item.text for item in items)


def cover_photo_ids(items):
    if any(not item.confirmed for item in items):
        raise ApiError(422, "ACTIVITY_UNCONFIRMED", "확인 안 한 활동이 있어요. 확인하거나 빼 주세요.")
    ids = list(dict.fromkeys(item.cover_photo_id for item in items if item.cover_photo_id is not None))
    if len(ids) > 3:
        raise ApiError(422, "VALIDATION_FAILED", problem="대표 사진은 하루 최대 3장이에요.")
    return ids


def validate_covers(ids, photos, org_id, classroom_id, note_date):
    allowed = {p["id"] for p in photos if p["org_id"] == org_id and p["classroom_id"] == classroom_id
               and p["taken_on"] == note_date and p["status"] != "removed"}
    for photo_id in ids:
        if photo_id not in allowed:
            raise ApiError(422, "VALIDATION_FAILED", photo_id=photo_id,
                           problem="그 반·그 날짜의 삭제하지 않은 사진을 골라 주세요.")


def note_photos(items, photos, org_id, classroom_id, note_date, child_id):
    allowed = {str(p["id"]): p for p in photos if p["org_id"] == org_id and p["classroom_id"] == classroom_id
               and p["taken_on"] == note_date and p["status"] != "removed" and child_id not in p["hidden"]
               and (p.get("audience") is None or child_id in p["audience"])}
    result, seen = [], set()
    for item in items:
        key = str(item.get("cover_photo_id"))
        if key in allowed and key not in seen:
            seen.add(key)
            result.append({"photo_id": allowed[key]["id"], "file_url": f"/api/v1/class-photos/{key}/file",
                           "caption": item["title"]})
    return result


def still_told(text, day_text):
    """정정한 알림장에 그 활동 글이 남아 있나요. 말끝이나 오타만 고친 글은 같은 활동으로 봐서 함께 보낸 사진을 남겨요.

    처음 글자의 다섯에 넷이 두 글자 넘게 이어진 채 남았는지만 세요. 활동을 지우거나 다른 글로 바꾸면 사진도 빠져요.
    """
    if text in day_text:
        return True
    blocks = SequenceMatcher(None, text, day_text, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks if block.size > 1) >= len(text) * .8


def activity_evidence(items):
    # 그래프에는 반 공통 근거만 넘겨요. 사진 ID·얼굴 태그는 넘기지 않아요.
    return [{key: item[key] for key in ("title", "text", "sources", "confirmed")} for item in items]


class ActivitySuggestIn(InputModel):
    model_config = ConfigDict(extra="forbid")
    note_date: date
    photo_ids: list[UUID] = Field(min_length=1, max_length=10)
    teacher_text: str | None = Field(default=None, max_length=1000)

    @field_validator("note_date")
    @classmethod
    def not_future(cls, value):
        if value > datetime.now(KST).date():
            raise ValueError("오늘 또는 지난 날짜를 골라 주세요.")
        return value

    @field_validator("photo_ids")
    @classmethod
    def unique_photos(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("사진은 중복 없이 골라 주세요.")
        return value


class SuggestedActivity(BaseModel):
    candidate_id: UUID
    title: str = Field(min_length=1, max_length=50, pattern=r"\S")
    text: str = Field(min_length=1, max_length=500, pattern=r"\S")
    photo_ids: list[UUID]
    cover_photo_id: UUID | None
    sources: list[Literal["teacher_text", "daily_record", "photo"]]
    confirmed: StrictBool
    # 선생님만 보는 확인 안내예요. text는 학부모에게 그대로 갈 문장이라 선생님에게 하는 말은 여기로 나눠요.
    check_note: str | None = Field(default=None, max_length=200)


class SkippedPhoto(BaseModel):
    photo_id: UUID
    reason: str


class ActivitySuggestions(BaseModel):
    activities: list[SuggestedActivity] = Field(max_length=6)
    unused_photo_ids: list[UUID]
    skipped_photos: list[SkippedPhoto] = Field(default_factory=list)
    skipped_photo_count: int = 0


def suggestion_consent(connection, org_id, classroom_id, photo_ids):
    from app.modules.photos.class_photos import suggestion_consent as read_consent

    return read_consent(connection, org_id, classroom_id, photo_ids)


def suggest_access(role, homeroom):
    if role != "director" and (role != "teacher" or not homeroom):
        raise ApiError(403, "FORBIDDEN_ROLE")


def validate_suggest_photos(body, photos, org_id, classroom_id, faces, can_send):
    allowed = {p["id"] for p in photos if p["org_id"] == org_id and p["classroom_id"] == classroom_id
               and p["taken_on"] == body.note_date and p["status"] in ("ready", "published")}
    for photo_id in body.photo_ids:
        if photo_id not in allowed:
            raise ApiError(422, "VALIDATION_FAILED", photo_id=photo_id,
                           problem="그 반·그 날짜의 정리가 끝난 사진을 골라 주세요.")
    skipped = []
    for photo_id in body.photo_ids:
        detected = [f for f in faces if f.get("photo_id") == photo_id]
        if not can_send(photo_id, detected):
            problem = ("교사가 사진 속 모든 얼굴을 확인하고 보호자 동의가 있는 사진을 골라 주세요."
                       if detected else "얼굴을 찾지 못했어요. 사진에 아이가 없음을 확인하거나 다른 사진을 골라 주세요.")
            skipped.append(SkippedPhoto(photo_id=photo_id, reason=problem))
    return skipped


def photo_jpeg(photo):
    from app.core import media

    # 새 이미지에 픽셀만 복사해 EXIF·GPS·ICC와 원본의 부가 정보를 모두 빼요.
    with Image.open(media.path(photo["storage_path"])) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((1024, 1024))
        clean = Image.new("RGB", image.size)
        clean.paste(image)
        output = BytesIO()
        clean.save(output, format="JPEG", quality=85)
    return output.getvalue()


@llm.feature("알림장 활동 글 제안")
def openai_suggest(payload, photos):
    """이름만 추적해요. 본문·이미지·답을 기록하는 llm.traced는 쓰지 않아요."""
    try:
        from openai import OpenAI

        content = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
        for photo in photos:
            content.extend([
                {"type": "text", "text": f"photo_id: {photo['id']}"},
                {"type": "image_url", "image_url": {
                    "url": "data:image/jpeg;base64," + base64.b64encode(photo_jpeg(photo)).decode("ascii")}},
            ])
        model = llm.model_name("PHOTO")
        system = (Path(llm.__file__).resolve().parent / "prompts/note_activities.md").read_text(encoding="utf-8")
        with llm.model_call(model, "PHOTO", system=system, user="".join(p.get("text", "") for p in content)) as call:
            client = OpenAI(timeout=llm.TIMEOUT_SECONDS, max_retries=0)
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
                response_format={"type": "json_object"},
            )
            return json.loads(call.chat_text(response))
    except Exception as error:  # noqa: BLE001 - 추적 오류에도 원문·이미지·모델 답을 남기지 않아요
        raise llm.ModelError(type(error).__name__) from None


def bounded_openai(payload, photos):
    # SDK의 전송별 timeout 외에 사진 변환부터 응답까지 전체 대기를 30초로 제한해요.
    future = Future()

    def run():
        try:
            future.set_result(openai_suggest(payload, photos))
        except Exception as error:  # noqa: BLE001 - 호출 실패는 요청 스레드에서 공통 503으로 바꿔요
            future.set_exception(error)

    Thread(target=llm.keep_trace(run), daemon=True).start()
    return future.result(timeout=llm.TIMEOUT_SECONDS)


def mock_suggest(payload):
    """대역은 사진을 읽지 못해요. 적은 글마다 하나, 글이 없으면 고른 사진 전체를 한 후보로 내요."""
    ids = payload["photo_ids"]
    rows = [("선생님이 남긴 활동", payload["teacher_text"], "teacher_text")] if payload["teacher_text"] else []
    rows += [("관찰 기록 속 활동", value, "daily_record") for value in payload["daily_records"]]
    rows = rows[:6] or [("오늘의 활동 장면", "오늘 반에서 함께 활동했어요.", "photo")]
    activities = []
    for index, (title, text, source) in enumerate(rows):
        group = ids[index::len(rows)]
        activities.append({"title": title, "text": text[:500], "photo_ids": group,
                           "cover_photo_id": group[0] if group else None, "sources": [source],
                           "confirmed": source != "photo"})
    return {"activities": activities}


def normalize_suggestions(answer, payload):
    allowed = set(payload["photo_ids"])
    activities = []
    for raw in answer["activities"][:6]:
        try:
            if not isinstance(raw["photo_ids"], list):
                raise ValueError("사진 ID 목록이 아니에요.")
            raw = {**raw, "photo_ids": [p for p in raw["photo_ids"] if str(p) in allowed],
                   "cover_photo_id": raw["cover_photo_id"] if str(raw["cover_photo_id"]) in allowed else None}
            item = SuggestedActivity.model_validate({**raw, "candidate_id": uuid4()})
        except (ValueError, KeyError, TypeError):
            continue
        item.photo_ids = list(dict.fromkeys(item.photo_ids))
        if item.cover_photo_id not in item.photo_ids:
            item.cover_photo_id = None
        item.sources = list(dict.fromkeys(s for s in item.sources if (
            (s == "teacher_text" and payload["teacher_text"]) or (s == "daily_record" and payload["daily_records"])
            or (s == "photo" and item.photo_ids))))
        if not set(item.sources).intersection(("teacher_text", "daily_record")):
            item.confirmed = False
        activities.append(item)
    if not activities:
        raise ValueError("활동 후보가 없어요.")
    note_audit.candidates(activities, CHECK_NOTE)
    # 확인된 후보에는 안내를 붙이지 않고, 확인 안 된 후보에는 안내가 꼭 있게 해요.
    for item in activities:
        item.check_note = None if item.confirmed else ((item.check_note or "").strip() or CHECK_NOTE)
    used = {str(p) for item in activities for p in item.photo_ids}
    return ActivitySuggestions(activities=activities, unused_photo_ids=[p for p in payload["photo_ids"] if p not in used])


def suggest(body, photos, names, skipped_photos=()):
    requested_ids = body.photo_ids
    skipped_ids = {p.photo_id for p in skipped_photos}
    body = body.model_copy(update={"photo_ids": [p for p in body.photo_ids if p not in skipped_ids]})
    photos = [p for p in photos if p["id"] not in skipped_ids]
    if not body.photo_ids:
        return ActivitySuggestions(activities=[], unused_photo_ids=requested_ids, skipped_photos=skipped_photos,
                                   skipped_photo_count=len(skipped_photos)), "none"

    def masked(value):
        return mask_sensitive(mask_child_names(value, names))

    payload = {"note_date": body.note_date.isoformat(), "photo_ids": [str(p) for p in body.photo_ids],
               "teacher_text": masked(body.teacher_text or "").strip(),
               "daily_records": []}  # 반 공통 글이라 아이별 관찰 기록은 보내지 않아요(입력 모양은 그대로).
    provider = os.getenv("PHOTO_ACTIVITY_PROVIDER", "mock")
    try:
        if provider == "mock":
            answer = mock_suggest(payload)
        elif provider == "openai":
            answer = bounded_openai(payload, photos)
        else:
            raise ValueError("알 수 없는 활동 제안 공급자")
        result = normalize_suggestions(answer, payload)
        result.unused_photo_ids = [p for p in requested_ids if p in skipped_ids or p in result.unused_photo_ids]
        result.skipped_photos = list(skipped_photos)
        result.skipped_photo_count = len(skipped_photos)
        return result, provider
    except Exception:  # noqa: BLE001 - 실패 이유·모델 본문은 응답과 로그에 노출하지 않아요
        raise ApiError(503, "AI_UNAVAILABLE", "지금은 활동 글을 제안하지 못해요. 직접 적어 주세요.") from None
