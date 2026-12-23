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
from tests.integration.api.test_cards import detail as card_detail
from tests.integration.api.test_consultation_reminders import NOW, booking, notices
from tests.integration.api.test_consultations import choose, consultation_backend as consultation_backend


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


@pytest.mark.parametrize("mode", ["in_person", "video"])
def test_recording_starts_only_while_video_room_would_open(ctx, client, parent, teacher, mode):
    start, second = NOW+timedelta(days=1), timedelta(seconds=1)
    ctx.freeze(NOW)
    bid, rid = booking(ctx, start)
    change(ctx, bid, mode=mode, video_room=consultation_video.new_room() if mode == "video" else None)

    def send(value, at):
        ctx.freeze(at)
        return client.post(f"{BASE}/consultations/{bid}/recording-status", headers=teacher, json={"recording": value})

    def check(at, ok):
        response = send(True, at)
        if ok:
            assert response.status_code == 200 and same(response.json()["recording_started_at"], at)
            assert same(shown(client, parent, rid)["booking"]["recording_started_at"], at)
            assert send(False, at).json() == {"recording_started_at": None}
        else:
            err(response, 409, "INVALID_TRANSITION")
            assert shown(client, parent, rid)["booking"]["recording_started_at"] is None
        if mode == "video":  # 화상 방이 열리는 시간과 늘 같아요.
            joined = client.post(f"{BASE}/consultations/{bid}/join", headers=teacher)
            assert joined.status_code == (200 if ok else 409), joined.text

    opens, closes = start-timedelta(minutes=10), start+timedelta(minutes=60)
    for at, ok in ((NOW, False), (opens-second, False), (opens, True), (closes, True), (closes+second, False)):
        check(at, ok)
    # 상담이 늦어지면 닫는 시각만 예상 종료를 따라 늘어나요.
    until = start+timedelta(minutes=100)
    change(ctx, bid, expected_end_at=until)
    for at, ok in ((opens-second, False), (closes+second, True), (until+timedelta(minutes=30), True),
                   (until+timedelta(minutes=30)+second, False)):
        check(at, ok)
    # 전날 이미 켜 둔 표시도 시간과 상관없이 끌 수 있어요.
    change(ctx, bid, recording_started_at=NOW)
    assert send(False, NOW+second).json() == {"recording_started_at": None}
    assert shown(client, parent, rid)["booking"]["recording_started_at"] is None
    assert recorded(ctx) == [True, False]*4 + [False]
    change(ctx, bid, status="done")
    err(send(True, start), 409, "INVALID_TRANSITION")


def test_recording_opens_by_own_start_even_if_prior_runs_late(ctx, client, teacher):
    ctx.freeze(NOW)
    first, _ = booking(ctx)
    bid, _ = booking(ctx, NOW+timedelta(minutes=30))
    change(ctx, first, expected_end_at=NOW+timedelta(minutes=50))
    for at, status in ((NOW+timedelta(minutes=19), 409), (NOW+timedelta(minutes=20), 200)):
        ctx.freeze(at)
        assert client.post(f"{BASE}/consultations/{bid}/recording-status", headers=teacher,
                           json={"recording": True}).status_code == status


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


def ask(client, parent, teacher, mode=None, **changes):
    data = {"client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "consultation",
            "body": "[TEST] 친구 관계 상담", "consult_mode": mode, **changes}
    response = client.post(BASE+"/requests", headers=parent, json=data)
    if response.status_code != 202:
        return response
    rid = response.json()["request"]["id"]
    cid = next(c["id"] for c in client.get(BASE+"/cards?size=100", headers=teacher).json()["items"] if c["request_id"] == rid)
    return rid, cid, shown(client, parent, rid)["slots"]


def confirm(client, teacher, cid, slot, mode=None):
    return client.post(f"{BASE}/cards/{cid}/bookings", headers=teacher,
                       json={"version": 1, "slot_id": slot["id"], **({"mode": mode} if mode else {})})


@pytest.mark.parametrize("requested,chosen,expected", [(None, None, "in_person"), ("video", None, "video"),
                                                       ("video", "in_person", "in_person"), (None, "video", "video")])
def test_booking_mode_follows_teacher_then_request_then_in_person(ctx, client, parent, teacher, requested, chosen, expected):
    err(ask(client, parent, teacher, "video", type="inquiry"), 422, "VALIDATION_FAILED")
    rid, cid, slots = ask(client, parent, teacher, requested)
    assert shown(client, parent, rid)["requested_mode"] == card_detail(client, teacher, cid)["requested_mode"] == requested
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    response = confirm(client, teacher, cid, slots[0], chosen)
    assert response.status_code == 200, response.text
    assert response.json()["booking"] == shown(client, parent, rid)["booking"]
    assert response.json()["booking"]["mode"] == expected
    body, = [n["body"] for n in notices(ctx) if str(n["request_id"]) == rid and n["kind"] == "consultation_booked"]
    assert body.endswith("화상 상담" if expected == "video" else "대면 상담")


def test_full_room_blocks_only_in_person(ctx, client, parent, teacher):
    rid, cid, slots = ask(client, parent, teacher, "video")
    start = datetime.fromisoformat(slots[0]["period"]["start"])
    booking(ctx, start, teacher=seed.TEACHER_OTHER)
    offered = {mode: [s["period"]["start"] for s in ask(client, parent, teacher, mode)[2]] for mode in ("video", "in_person")}
    assert slots[0]["period"]["start"] in offered["video"] and slots[0]["period"]["start"] not in offered["in_person"]
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    # 대면으로는 막히지만 보호자가 고른 시간은 그대로 남아 화상으로 확정할 수 있어요.
    err(confirm(client, teacher, cid, slots[0], "in_person"), 409, "SLOT_TAKEN")
    assert shown(client, parent, rid)["slots"][0]["status"] == "chosen_by_parent"
    assert confirm(client, teacher, cid, slots[0]).status_code == 200


def test_chosen_video_slot_leaves_room_but_teacher_overlap_still_blocks(ctx, client, parent, teacher, director):
    rid, cid, slots = ask(client, parent, teacher, "video")
    other, other_card, others = ask(client, parent, teacher)
    assert choose(client, parent, rid, slots[:1]).status_code == 200
    # 같은 담임이면 화상이어도 같은 시간을 다시 고를 수 없고, 다른 담임의 대면 상담은 그 상담실을 쓸 수 있어요.
    err(choose(client, parent, other, others[:1]), 409, "SLOT_TAKEN")
    assert client.post(f"{BASE}/cards/{other_card}/reassign", headers=director,
                       json={"assignee_id": str(seed.TEACHER_OTHER), "reason": "[TEST] 담당 변경"}).status_code == 200
    assert others[0]["id"] in [s["id"] for s in shown(client, parent, other)["slots"]]
    assert choose(client, parent, other, others[:1]).status_code == 200
    # 그 보호자가 확보한 상담실은 화상 상담을 대면으로 확정하거나 바꾸면서 가져갈 수 없어요.
    err(confirm(client, teacher, cid, slots[0], "in_person"), 409, "SLOT_TAKEN")
    booked = confirm(client, teacher, cid, slots[0])
    assert booked.status_code == 200
    err(client.patch(f"{BASE}/consultations/{booked.json()['booking']['id']}/mode", headers=teacher,
                     json={"mode": "in_person"}), 409, "SLOT_TAKEN")


def test_switch_to_in_person_needs_free_room(ctx, client, teacher, monkeypatch):
    ctx.freeze(NOW)
    start = NOW+timedelta(minutes=5)
    bid, rid = booking(ctx, start)
    change(ctx, bid, mode="video", video_room=consultation_video.new_room())
    other, _ = booking(ctx, start, teacher=seed.TEACHER_OTHER)

    def switch():
        return client.patch(f"{BASE}/consultations/{bid}/mode", headers=teacher, json={"mode": "in_person"})

    err(switch(), 409, "SLOT_TAKEN")
    if ctx.engine:  # 확인한 직후 다른 확정이 끼어들면 DB 제약이 막아요.
        from app.modules.consultations import bookings
        with monkeypatch.context() as patch:
            patch.setattr(bookings, "_taken", lambda *a, **kw: False)
            err(switch(), 409, "SLOT_TAKEN")
    assert shown(client, teacher, rid)["booking"]["mode"] == "video"
    change(ctx, other, status="cancelled")
    assert switch().status_code == 200
