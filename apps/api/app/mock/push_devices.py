"""휴대폰 알림 기기 토큰의 메모리 판이에요. 모의 서버는 폰으로 보내지 않아요."""

from datetime import datetime, timezone

from app.mock import store


def register(user, token, platform):
    with store._lock:
        devices = store.state().push_devices
        now = datetime.now(timezone.utc)
        created = devices.get(token, {}).get("created_at", now)
        devices[token] = dict(org_id=user.org_id, user_id=user.id, platform=platform, created_at=created, last_seen_at=now)


def remove(user, token):
    with store._lock:
        devices = store.state().push_devices
        if (row := devices.get(token)) and (row["user_id"], row["org_id"]) == (user.id, user.org_id):
            del devices[token]
