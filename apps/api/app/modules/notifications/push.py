"""이미 보낸(sent) 앱 안 알림을 휴대폰(FCM)에도 띄워요.

잠금 화면에 보이고 구글을 거치므로 종류별로 정해진 제목과 고정 문장만 보내요. 아이 이름·글·알림 본문은 보내지 않아요.
앱 안 알림을 커밋한 뒤에 따로 불러서, 구글이 느리거나 죽어도 앱 안 알림과 행 잠금은 늦어지지 않아요.
"""

import base64
import json
import logging
import os
import time
from collections import Counter
from datetime import datetime, timedelta
from functools import partial
from threading import Lock

import httpx
from sqlalchemy import text

from app.core.constants import NOTIFICATION_TITLES, notification_title
from app.core.db import transaction
from app.core.schedule import KST

log = logging.getLogger(__name__)

PUSH_BODY = "유치온에서 확인해 주세요."
DEFAULT_TITLE = "새 알림이 왔어요"
CHANNEL_ID = "yuchion_default"
# 늦으면 안 되는 알림은 high로 보내 폰 절전(Doze) 중에도 바로 떠요.
URGENT_KINDS = frozenset({"urgent_complaint", "bus_arriving", "care_requested", "cancelled", "care_handled",
                          "consultation_starting", "consultation_cancelled", "consultation_delayed"})
MAX_AGE = timedelta(hours=1)  # 처음 켜거나 오래 멈췄다 켜져도 옛 알림이 쏟아지지 않게 해요
BATCH = 500  # 9시에 밤사이 알림이 몰려도 한 사람 것이 여러 묶음으로 갈리지 않게 넉넉히 잡아요
TIMEOUT = httpx.Timeout(5.0, connect=3.0)
ATTEMPTS = 3
PASS_SECONDS = 20  # 한 번에 이만큼만 써요. 남은 것은 이번에는 건너뛰어요(앱 안 알림은 이미 있어요)
RETRY_CODES = frozenset({"UNAVAILABLE", "INTERNAL", "QUOTA_EXCEEDED", "TIMEOUT", "NETWORK", "HTTP_429", "HTTP_500",
                         "HTTP_502", "HTTP_503", "HTTP_504"})
# 404 UNREGISTERED만 바로 지워요. 403(권한 막힘)은 우리 쪽 문제라 기기를 지우지 않아요.
DEAD_CODES = frozenset({"UNREGISTERED"})
# 400 INVALID_ARGUMENT는 보낸 글 모양이 틀려도 와요. 토큰 탓이라는 글일 때만, 한 번에 몇 개일 때만 지워요.
INVALID_TOKEN = "INVALID_TOKEN"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
URL = "https://fcm.googleapis.com/v1/projects/{project}/messages:send"


def register(user, token, platform):
    # 같은 토큰을 다른 사람이 등록하면(공용 폰·계정 바꾸기) 지금 사람 것으로 옮겨요.
    with transaction() as connection:
        connection.execute(text("""
            INSERT INTO push_devices(token,org_id,user_id,platform) VALUES (:token,:org,:user,:platform)
            ON CONFLICT (token) DO UPDATE SET org_id=EXCLUDED.org_id,user_id=EXCLUDED.user_id,
                platform=EXCLUDED.platform,last_seen_at=now()
        """), dict(token=token, org=user.org_id, user=user.id, platform=platform))


def remove(user, token):
    with transaction() as connection:
        connection.execute(text("DELETE FROM push_devices WHERE token=:token AND user_id=:user AND org_id=:org"),
                           dict(token=token, user=user.id, org=user.org_id))


def push_title(kind, request_type=None):
    # DB title에는 행사 이름 같은 자유 글이 들어가는 종류가 있어서 쓰지 않고, 종류별 고정 제목만 써요.
    return notification_title(kind, request_type) if kind in NOTIFICATION_TITLES else DEFAULT_TITLE


def message(notification_id, kind, request_type, token, title=None):
    rescheduled = kind == "consultation_cancelled" and title == notification_title(kind, rescheduled=True)
    safe_title = notification_title(kind, request_type, rescheduled=True) if rescheduled else push_title(kind, request_type)
    return {"message": {
        "token": token,
        "notification": {"title": safe_title, "body": PUSH_BODY},
        "data": {"notification_id": str(notification_id), "kind": kind},
        "android": {"priority": "high" if kind in URGENT_KINDS else "normal",
                    "notification": {"channel_id": CHANNEL_ID}},
    }}


def summary(count, token):
    """급하지 않은 알림이 겹치면 하나로 알려요. 번호 0은 목록에 없어서, 누르면 앱이 알림 목록에 머물러요."""
    return {"message": {
        "token": token,
        "notification": {"title": f"새 알림이 {count}개 있어요", "body": PUSH_BODY},
        "data": {"notification_id": "0", "kind": "summary"},
        "android": {"priority": "normal", "notification": {"channel_id": CHANNEL_ID}},
    }}


def _bundle(rows):
    """기기마다 보낼 것. 급한 것은 하나씩 먼저, 급하지 않은 것이 둘 이상이면 한 번에.
    밤에 쌓인 알림이 9시에 한꺼번에 나갈 때 선생님 휴대폰이 글 수만큼 울리지 않아요."""
    urgent, calm = [], {}
    for row in rows:
        if row.kind in URGENT_KINDS:
            urgent.append(([row.id], message(row.id, row.kind, row.request_type, row.token, getattr(row, "title", None))))
        else:
            calm.setdefault(row.token, []).append(row)
    return urgent + [([r.id for r in group], summary(len(group), token) if len(group) > 1
                      else message(group[0].id, group[0].kind, group[0].request_type, token, getattr(group[0], "title", None)))
                     for token, group in calm.items()]


def error_code(response):
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = (body.get("error") if isinstance(body, dict) else None) or {}
    code = next((d["errorCode"] for d in error.get("details") or () if isinstance(d, dict) and d.get("errorCode")),
                None) or error.get("status") or f"HTTP_{response.status_code}"
    if code == "INVALID_ARGUMENT" and "registration token" in str(error.get("message", "")):
        return INVALID_TOKEN
    return code


class Fcm:
    """FCM HTTP v1 전송기. 서비스 계정의 접근 토큰은 만료 전까지 다시 써요."""

    def __init__(self, raw):
        from google.oauth2 import service_account
        info = json.loads(base64.b64decode(raw))
        self.project = info["project_id"]
        self.credentials = service_account.Credentials.from_service_account_info(info, scopes=[SCOPE])
        self.client = httpx.Client(timeout=TIMEOUT)
        self.lock = Lock()

    def access_token(self):
        with self.lock:
            if not self.credentials.valid:
                from google.auth.transport.requests import Request
                self.credentials.refresh(partial(Request(), timeout=TIMEOUT.read))
            return self.credentials.token

    def send(self, body):
        try:
            response = self.client.post(URL.format(project=self.project), json=body,
                                        headers={"Authorization": f"Bearer {self.access_token()}"})
        except httpx.TimeoutException:
            return "TIMEOUT"
        except httpx.HTTPError:
            return "NETWORK"
        except Exception as error:  # 접근 토큰 발급 실패. 글은 남기지 않고 종류만 남겨요
            return f"AUTH_{type(error).__name__}"
        return None if response.status_code == 200 else error_code(response)


_senders = {}
_senders_lock = Lock()


def sender():
    raw = os.getenv("FCM_SERVICE_ACCOUNT_B64", "").strip()
    if not raw:
        return None
    with _senders_lock:
        if raw not in _senders:
            _senders.clear()
            _senders[raw] = Fcm(raw)
        return _senders[raw]


def _claim(now):
    with transaction() as connection:
        ids = list(connection.scalars(text("""
            WITH due AS (
                SELECT n.id FROM notifications n JOIN users u ON (u.id,u.org_id)=(n.recipient_id,n.org_id)
                WHERE n.status='sent' AND n.pushed_at IS NULL AND n.read_at IS NULL AND n.sent_at>=:since
                  AND u.is_active
                ORDER BY n.id LIMIT :limit FOR UPDATE OF n SKIP LOCKED)
            UPDATE notifications n SET pushed_at=:now FROM due WHERE n.id=due.id RETURNING n.id
        """), dict(now=now, since=now - MAX_AGE, limit=BATCH)))
        if not ids:
            return []
        return connection.execute(text("""
            SELECT n.id,n.kind,n.title,r.type AS request_type,d.token
            FROM notifications n JOIN push_devices d ON (d.user_id,d.org_id)=(n.recipient_id,n.org_id)
            LEFT JOIN requests r ON (r.id,r.org_id)=(n.request_id,n.org_id)
            WHERE n.id=ANY(:ids) ORDER BY n.id,d.token
        """), dict(ids=ids)).all()


def _send(fcm, body, deadline):
    for attempt in range(ATTEMPTS):
        code = fcm.send(body)
        if code not in RETRY_CODES or attempt == ATTEMPTS - 1 or time.monotonic() + 2 ** attempt / 2 > deadline:
            return code
        time.sleep(2 ** attempt / 2)


def send_recent(now=None):
    """방금 sent가 된 알림을 기기마다 한 번만 보내요. 맡은 표시(pushed_at)를 먼저 커밋해서 두 번 가지 않아요."""
    fcm = sender()
    if fcm is None:
        return 0
    rows = _claim(now or datetime.now(KST))
    deadline = time.monotonic() + PASS_SECONDS
    errors, dead, invalid, sent = Counter(), [], [], 0
    tried, skipped = set(), set()
    for ids, body in _bundle(rows):
        token = body["message"]["token"]
        if time.monotonic() > deadline:
            errors["SKIPPED"] += 1
            skipped.update(ids)
            continue
        tried.update(ids)
        code = _send(fcm, body, deadline)
        if code is None:
            sent += 1
            continue
        errors[code] += 1
        if code in DEAD_CODES:
            dead.append(token)
        elif code == INVALID_TOKEN:
            invalid.append(token)
    # 틀린 토큰이 한꺼번에 많으면 토큰보다 우리 글이 틀렸을 수 있어서 지우지 않고 기록만 해요.
    if len(invalid) <= max(2, sent):
        dead += invalid
    if dead:
        with transaction() as connection:
            connection.execute(text("DELETE FROM push_devices WHERE token=ANY(:tokens)"), dict(tokens=dead))
    if skipped - tried:
        # 한 기기에도 못 보낸 알림만 맡은 표시를 풀어 다음 분에 이어 보내요. 한 기기라도 시도했으면 두 번 가지 않게 둬요.
        with transaction() as connection:
            connection.execute(text("UPDATE notifications SET pushed_at=NULL WHERE id=ANY(:ids)"),
                               dict(ids=sorted(skipped - tried)))
    if rows:
        # 토큰·제목·사람 이름은 남기지 않아요. 개수와 오류 종류만 남겨요.
        log.info("push sent=%d failed=%d removed=%d errors=%s", sent, sum(errors.values()), len(dead),
                 dict(errors))
    return sent
