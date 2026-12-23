"""[TEST] 휴대폰 알림 내용·전송기: 모든 알림 종류에서 정해진 제목만 가고, 접근 토큰을 다시 쓰고, 열쇠가 없으면 아무것도 안 해요."""

import json
import sys
import types
from importlib import import_module

import httpx
import pytest

from app.core.constants import NOTIFICATION_TITLES, RISK_NOTICE_TYPE_NAMES
from app.modules.notifications import push

KINDS = import_module("apps.api.migrations.versions.0066_more_notifications")
ALL_KINDS = {k.strip(" '") for k in f"{KINDS.PREVIOUS_KINDS},{KINDS.NEW_KINDS}".split(",")}


def test_every_kind_sends_only_a_fixed_title_and_no_free_text():
    assert len(ALL_KINDS) > 30 and "memory_candidate" in ALL_KINDS
    allowed = set(NOTIFICATION_TITLES.values()) | {push.DEFAULT_TITLE} | {
        NOTIFICATION_TITLES[k].replace("민원", name) for k in ("urgent_complaint", "uncertain_complaint")
        for name in RISK_NOTICE_TYPE_NAMES.values()}
    for kind in sorted(ALL_KINDS):
        for request_type in (None, "inquiry", "consultation", "complaint", "medication", "pickup"):
            body = push.message(42, kind, request_type, "[TEST] token")["message"]
            assert set(body) == {"token", "notification", "data", "android"}
            assert body["notification"]["title"] in allowed
            assert body["notification"]["body"] == "유치온에서 확인해 주세요."
            assert body["data"] == {"notification_id": "42", "kind": kind}
            assert body["android"]["notification"] == {"channel_id": "yuchion_default"}
            assert body["android"]["priority"] == ("high" if kind in (
                "urgent_complaint", "bus_arriving", "care_requested", "cancelled", "care_handled",
                "consultation_starting", "consultation_cancelled", "consultation_delayed") else "normal")
            assert not {"하늘", "바다", "노을", "이유:"} & set(json.dumps(body, ensure_ascii=False).split())


def test_access_token_is_reused_and_dead_token_is_recognised(monkeypatch):
    refreshed = []

    class Credentials:
        valid, token = False, None

        def refresh(self, request):
            refreshed.append(request.keywords)
            self.valid, self.token = True, "[TEST] access"

    module = types.ModuleType("google.auth.transport.requests")
    module.Request = lambda: (lambda *a, **k: None)
    for name in ("google", "google.auth", "google.auth.transport"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", module)
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers["Authorization"]))
        token = json.loads(request.content)["message"]["token"]
        if token == "dead":
            return httpx.Response(404, json={"error": {"status": "NOT_FOUND", "details": [
                {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "UNREGISTERED"}]}})
        if token == "slow":
            raise httpx.ReadTimeout("[TEST]")
        return httpx.Response(200, json={"name": "projects/p/messages/1"})

    fcm = object.__new__(push.Fcm)
    fcm.project, fcm.credentials, fcm.lock = "demo-project", Credentials(), push.Lock()
    fcm.client = httpx.Client(transport=httpx.MockTransport(handler))
    assert fcm.send(push.message(1, "note_sent", None, "live")) is None
    assert fcm.send(push.message(2, "note_sent", None, "dead")) == "UNREGISTERED"
    assert fcm.send(push.message(3, "note_sent", None, "slow")) == "TIMEOUT"
    assert refreshed == [{"timeout": 5.0}]  # 한 번 받은 접근 토큰을 다시 써요
    assert seen[0] == ("https://fcm.googleapis.com/v1/projects/demo-project/messages:send", "Bearer [TEST] access")
    token_text = "The registration token is not a valid FCM registration token"
    bad = httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT", "message": token_text, "details": [
        {"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError", "errorCode": "INVALID_ARGUMENT"}]}})
    assert push.error_code(bad) == "INVALID_TOKEN"
    shape = httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT", "message": "Invalid value at 'message'"}})
    assert push.error_code(shape) == "INVALID_ARGUMENT"
    denied = httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED", "message": "denied"}})
    assert push.error_code(denied) == "PERMISSION_DENIED" and "PERMISSION_DENIED" not in push.DEAD_CODES
    assert push.error_code(httpx.Response(503, text="x")) == "HTTP_503"


def test_only_temporary_errors_retry_a_few_times(monkeypatch):
    monkeypatch.setattr(push.time, "sleep", lambda seconds: None)

    class Flaky:
        def __init__(self, answers):
            self.answers, self.calls = list(answers), 0

        def send(self, body):
            self.calls += 1
            return self.answers.pop(0)

    for answers, result, calls in ((["UNAVAILABLE", "HTTP_503", None], None, 3),
                                   (["UNAVAILABLE"] * 5, "UNAVAILABLE", 3), (["UNREGISTERED"], "UNREGISTERED", 1)):
        fake = Flaky(answers)
        assert push._send(fake, {}, push.time.monotonic() + 60) == result and fake.calls == calls


def test_no_key_does_nothing(monkeypatch):
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_B64", " ")
    monkeypatch.setattr(push, "_claim", lambda now: pytest.fail("[TEST] DB를 건드림"))
    assert push.sender() is None and push.send_recent() == 0
