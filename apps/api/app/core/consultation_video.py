"""두 저장소가 같은 접속 시간과 방 제공자 규칙을 써요."""

from datetime import timedelta
from secrets import token_urlsafe

from app.core.config import settings
from app.core.errors import ApiError


def new_room():
    return token_urlsafe(32)


def check(booking, now, *, joining=False):
    start, end = booking["period"]["start"], booking["period"]["end"]
    opens, closes = start - timedelta(minutes=10), end + timedelta(minutes=30)
    if booking["status"] != "confirmed" or (joining and (
            booking["mode"] != "video" or not opens <= now <= closes)) or (not joining and now >= start):
        raise ApiError(409, "INVALID_TRANSITION")
    if joining:
        provider = settings.video_provider
        base = "https://meet.jit.si/" if provider == "jitsi" else "/mock/consultations/"
        return {"room_url": base + booking["video_room"], "provider": provider,
                "opens_at": opens, "closes_at": closes}


def mode_message(mode):
    return "상담 방식이 화상으로 바뀌었어요." if mode == "video" else "상담 방식이 대면으로 바뀌었어요."
