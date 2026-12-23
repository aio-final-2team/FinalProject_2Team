"""두 저장소가 같은 접속 시간과 방 제공자 규칙을 써요."""

from datetime import timedelta
from secrets import token_urlsafe

import jwt

from app.core import config
from app.core.config import settings
from app.core.errors import ApiError


def require_available(mode, field="mode"):
    if mode == "video" and not config.settings.optional_features:  # 화상 상담(선택 기능)이 꺼지면 대면만 골라요.
        raise ApiError(422, "VALIDATION_FAILED", field=field, problem="지금은 화상 상담을 쓸 수 없어요.")


def booking_mode(chosen, requested):
    """확정 방식은 담임이 고른 값, 보호자가 신청 때 고른 값, 대면 순서로 정해요."""
    mode = chosen or requested or "in_person"
    require_available(mode)
    return mode


def new_room():
    return token_urlsafe(32)


def entry_token(user, room, now, closes):
    # 우리 서버 Jitsi는 이 입장권이 있어야 방을 열고 들어가요. 방 이름·끝 시각이 묶여 있어 다른 방·늦은 입장은 막혀요.
    label = "담임 선생님" if user.role == "teacher" else "보호자"
    return jwt.encode({"aud": "jitsi", "iss": settings.jitsi_app_id, "sub": "meet.jitsi", "room": room,
                       "nbf": int(now.timestamp()) - 60, "exp": int(closes.timestamp()),
                       "context": {"user": {"id": str(user.id), "name": label, "moderator": user.role == "teacher"}}},
                      settings.jitsi_app_secret, algorithm="HS256")


def opens_at(booking):
    """상담 시작 10분 전. 화상 입장과 녹음 켜기가 같이 써요."""
    return booking["period"]["start"] - timedelta(minutes=10)


def closes_at(booking):
    """상담이 끝난 것으로 보는 시각. 화상 입장·입장권·녹음 중 표시가 같이 써요."""
    return (booking["expected_end_at"] or booking["period"]["end"]) + timedelta(minutes=30)


def recording_since(booking, now, noted_at):
    """지금 녹음 중이면 켠 시각이에요. 상담이 끝났거나 켠 뒤에 상담 기록이 올라왔으면 None이에요."""
    since = booking["recording_started_at"]
    if since and booking["status"] == "confirmed" and now <= closes_at(booking) and not (noted_at and noted_at >= since):
        return since
    return None


def view(booking, room, expected_start_at, noted_at, now):
    """참여자가 보는 확정 예약. 화상 방 이름과 앞 상담의 정보는 넣지 않아요."""
    return {**{key: booking[key] for key in ("id", "period", "mode", "expected_end_at")}, "room": room,
            "expected_start_at": expected_start_at, "recording_started_at": recording_since(booking, now, noted_at)}


def check(booking, now, *, joining=False, user=None):
    start, opens, closes = booking["period"]["start"], opens_at(booking), closes_at(booking)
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
