"""상담 화면이 쓰는 예상 시작·녹음 상태·보호자 알림·상담 방식을 두 저장소에서 확인해요."""

from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import consultations as analysis
from app import backend
from app.core import config, consultation_notes, consultation_video
from app.core.constants import CONSENT_VERSION
from app.core.db import get_engine
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_consultation_reminders import NOW, booking, notices
from tests.integration.api.test_consultations import consultation_backend as consultation_backend


@pytest.fixture
def ctx(consultation_backend, monkeypatch):
    if consultation_backend == "db":
        from app.modules.consents import consents
        from app.modules.consultations import bookings, reminders, video
        from app.modules.notifications import notifications
        clocks = (bookings, reminders, video)
    else:
        from app.mock import consents, consultation_reminders as reminders, consultation_video as video, notifications
        clocks = (reminders,)
    for name, module in dict(consents=consents, consultation_reminders=reminders, consultation_video=video,
                             notifications=notifications).items():
        monkeypatch.setattr(backend, name, module)
    monkeypatch.setattr(consultation_video, "settings", replace(consultation_video.settings, video_provider="mock"))

    def freeze(at):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return at.astimezone(tz)
        monkeypatch.setattr(store, "now", lambda: at)
        for module in (consultation_notes, *clocks):
            monkeypatch.setattr(module, "datetime", Clock)
    return SimpleNamespace(engine=get_engine() if consultation_backend == "db" else None, freeze=freeze)


def change(ctx, bid, **values):
    if ctx.engine is None:
        vars(store.state().bookings[bid]).update(values)
    else:
        with ctx.engine.begin() as c:
            c.execute(text(f"UPDATE consultation_bookings SET {','.join(f'{k}=:{k}' for k in values)} WHERE id=:id"),
                      {**values, "id": bid})


def withdraw(ctx, user=seed.PARENT):
    if ctx.engine is None:
        store.state().consents = {k: v for k, v in store.state().consents.items() if k[1:3] != (user, "ai_processing")}
    else:
        with ctx.engine.begin() as c:
            c.execute(text("DELETE FROM user_consents WHERE user_id=:user AND item='ai_processing' AND terms_version=:v"),
                      {"user": user, "v": CONSENT_VERSION})


def recorded(ctx):
    if ctx.engine is None:
        return [e.detail["recording"] for e in store.state().events if e.action == "consultation_recording_changed"]
    with ctx.engine.connect() as c:
        return list(c.scalars(text("SELECT (detail->>'recording')::boolean FROM events "
                                   "WHERE action='consultation_recording_changed' ORDER BY id")))


def shown(client, headers, rid):
    response = client.get(f"{BASE}/requests/{rid}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["consultation"]


def same(value, expected):
    return value is not None and datetime.fromisoformat(value) == expected


def test_delayed_prior_gives_only_expected_start(ctx, client, parent, teacher):
    ctx.freeze(NOW)
    first, first_request = booking(ctx)
    _, rid = booking(ctx, NOW+timedelta(minutes=10))
    assert shown(client, parent, rid)["booking"]["expected_start_at"] is None
    until = NOW+timedelta(minutes=35)
    assert client.post(f"{BASE}/consultations/{first}/delay", headers=teacher,
                       json={"expected_end_at": until.isoformat()}).status_code == 200
    for headers in (parent, teacher):
        row = shown(client, headers, rid)["booking"]
        assert set(row) == {"id", "room", "period", "mode", "expected_end_at", "expected_start_at", "recording_started_at"}
        assert same(row["expected_start_at"], until) and row["expected_end_at"] is None
    whole = client.get(f"{BASE}/requests/{rid}", headers=parent).text
    assert str(first) not in whole and str(first_request) not in whole
    current = shown(client, parent, first_request)["booking"]
    assert same(current["expected_end_at"], until) and current["expected_start_at"] is None
    ctx.freeze(until)
    assert shown(client, parent, rid)["booking"]["expected_start_at"] is None


def test_long_delay_keeps_video_room_and_ticket_open(ctx, client, parent, teacher, monkeypatch):
    import jwt
    secret = "[TEST] jitsi-secret-32-bytes-minimum!!"
    monkeypatch.setattr(consultation_video, "settings", replace(
        consultation_video.settings, video_provider="jitsi", jitsi_app_id="yuchion", jitsi_app_secret=secret))
    bid, _ = booking(ctx)
    until = NOW+timedelta(minutes=100)
    change(ctx, bid, mode="video", video_room=consultation_video.new_room(), expected_end_at=until)
    closes = until+timedelta(minutes=30)
    for at, status in ((NOW+timedelta(minutes=60), 200), (closes, 200), (closes+timedelta(seconds=1), 409)):
        ctx.freeze(at)
        for headers in (parent, teacher):
            response = client.post(f"{BASE}/consultations/{bid}/join", headers=headers)
            assert response.status_code == status, response.text
            if status == 200:
                claims = jwt.decode(response.json()["room_url"].split("?jwt=")[1], secret, algorithms=["HS256"],
                                    audience="jitsi", options={"verify_exp": False, "verify_nbf": False})
                assert same(response.json()["closes_at"], closes) and claims["exp"] == int(closes.timestamp())


def test_recording_status_permissions_repeat_and_cleanup(ctx, client, parent, teacher, teacher_other, director):
    ctx.freeze(NOW)
    bid, rid = booking(ctx)
    url = f"{BASE}/consultations/{bid}/recording-status"

    def send(value, headers=teacher):
        return client.post(url, headers=headers, json={"recording": value})

    for headers in (parent, teacher_other, director):
        err(send(True, headers), 403, "FORBIDDEN_ROLE")
    assert send(False).json() == {"recording_started_at": None} and recorded(ctx) == []
    assert same(send(True).json()["recording_started_at"], NOW)
    ctx.freeze(NOW+timedelta(minutes=5))
    assert same(send(True).json()["recording_started_at"], NOW)
    for headers in (parent, teacher):
        assert same(shown(client, headers, rid)["booking"]["recording_started_at"], NOW)
    assert recorded(ctx) == [True]
    # 보호자가 도중에 동의를 거두면 새로 켜지는 못하고 끌 수는 있어요.
    withdraw(ctx)
    assert send(False).json() == send(False).json() == {"recording_started_at": None}
    assert shown(client, parent, rid)["booking"]["recording_started_at"] is None and recorded(ctx) == [True, False]
    err(send(True), 422, "VALIDATION_FAILED")
    assert recorded(ctx) == [True, False]
    # 끄지 않고 끝난 상담과 음성이 올라온 상담은 녹음 중으로 남지 않아요.
    change(ctx, bid, recording_started_at=NOW)
    ctx.freeze(NOW+timedelta(minutes=40))
    assert same(shown(client, parent, rid)["booking"]["recording_started_at"], NOW)
    ctx.freeze(NOW+timedelta(minutes=40, seconds=1))
    assert shown(client, parent, rid)["booking"]["recording_started_at"] is None
    change(ctx, bid, status="done")
    err(send(False), 409, "INVALID_TRANSITION")


def test_uploaded_audio_ends_recording_and_closed_booking_cannot_start(ctx, client, parent, teacher, tmp_path, monkeypatch):
    from app.core import media
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    ctx.freeze(NOW)
    bid, rid = booking(ctx)
    url = f"{BASE}/consultations/{bid}/recording-status"
    assert client.post(url, headers=teacher, json={"recording": True}).status_code == 200
    ctx.freeze(NOW+timedelta(minutes=5))
    user = SimpleNamespace(id=seed.TEACHER, org_id=seed.ORG, role="teacher")
    consultation_notes.upload(user, bid, (analysis.FIXTURES / "consult-01.mp3").read_bytes())
    assert shown(client, parent, rid)["booking"]["recording_started_at"] is None
    ctx.freeze(NOW+timedelta(minutes=41))
    err(client.post(url, headers=teacher, json={"recording": True}), 409, "INVALID_TRANSITION")


def test_parent_gets_ending_and_extension_notice_once(ctx, client, parent, teacher):
    ctx.freeze(NOW)
    bid, rid = booking(ctx)
    sweep = backend.consultation_reminders.sweep_consultation_notifications
    assert sweep(NOW) == 2 and sweep(NOW) == 0
    ending = {n["recipient_id"]: n["body"] for n in notices(ctx)}
    assert set(ending) == {seed.PARENT, seed.TEACHER} and ending[seed.PARENT] != ending[seed.TEACHER]
    data = {"expected_end_at": (NOW+timedelta(minutes=40)).isoformat()}
    for _ in range(2):
        assert client.post(f"{BASE}/consultations/{bid}/delay", headers=teacher, json=data).status_code == 200
    assert sweep(NOW+timedelta(minutes=1)) == 0
    rows = [n for n in notices(ctx) if n["kind"] == "consultation_delayed"]
    assert [(n["recipient_id"], n["request_id"], n["title"]) for n in rows] == [(seed.PARENT, rid, "상담이 조금 길어져요")]
    assert "10:00" in rows[0]["body"] and "대체 시간" not in rows[0]["body"]
    assert {n["status"] for n in notices(ctx) if n["kind"] == "consultation_ending"} == {"held"}
    if ctx.engine:
        from app.modules.notifications.delivery import deliver_pending
        deliver_pending(NOW+timedelta(minutes=1))
        assert [n["status"] for n in notices(ctx) if n["kind"] == "consultation_delayed"] == ["sent"]
    assert sweep(NOW+timedelta(minutes=30)) == 2


def test_transcript_needs_guardian_consent(ctx, client, teacher, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a", consultation_analyzer="stub"))
    script = analysis.registered((analysis.FIXTURES / "consult-01.mp3").read_bytes())
    data = dict(classroom_id=str(seed.CLASS_STAR), child_id=str(seed.CHILD), work_type="consult_summary",
                body="[TEST] 요약", transcript="\n".join(f"{role}: {line}" for role, line in script["lines"]))

    def send():
        return client.post(BASE+"/staff/instructions", headers=teacher, json={**data, "client_request_id": str(uuid4())})

    assert send().status_code == 200
    withdraw(ctx)
    monkeypatch.setattr(analysis, "summarize", lambda *a, **kw: pytest.fail("[TEST] 동의 없이 요약하면 안 돼요"))
    response = send()
    err(response, 422, "VALIDATION_FAILED")
    assert response.json()["error"]["details"]["field"] == "child_id"
