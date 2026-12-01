"""두 저장소가 같은 접속 시간과 방 제공자 규칙을 써요."""

from datetime import timedelta
from secrets import token_urlsafe

import jwt

from app.core.config import settings
from app.core.errors import ApiError


def new_room():
    return token_urlsafe(32)


def entry_token(user, room, now, closes):
    # 우리 서버 Jitsi는 이 입장권이 있어야 방을 열고 들어가요. 방 이름·끝 시각이 묶여 있어 다른 방·늦은 입장은 막혀요.
    label = "담임 선생님" if user.role == "teacher" else "보호자"
    return jwt.encode({"aud": "jitsi", "iss": settings.jitsi_app_id, "sub": "meet.jitsi", "room": room,
                       "nbf": int(now.timestamp()) - 60, "exp": int(closes.timestamp()),
                       "context": {"user": {"id": str(user.id), "name": label, "moderator": user.role == "teacher"}}},
                      settings.jitsi_app_secret, algorithm="HS256")


def check(booking, now, *, joining=False, user=None):
    start, end = booking["period"]["start"], booking["period"]["end"]
    opens, closes = start - timedelta(minutes=10), end + timedelta(minutes=30)
    if booking["status"] != "confirmed" or (joining and (
            booking["mode"] != "video" or not opens <= now <= closes)) or (not joining and now >= start):
        raise ApiError(409, "INVALID_TRANSITION")
    if joining:
        provider, room = settings.video_provider, booking["video_room"]
        if provider != "jitsi":
            url = "/mock/consultations/" + room
        elif settings.jitsi_app_secret:
            url = f"{settings.jitsi_url}/{room}?jwt={entry_token(user, room, now, closes)}"
        else:
            url = f"{settings.jitsi_url}/{room}"
        return {"room_url": url, "provider": provider, "opens_at": opens, "closes_at": closes}


def mode_message(mode):
    return "상담 방식이 화상으로 바뀌었어요." if mode == "video" else "상담 방식이 대면으로 바뀌었어요."
