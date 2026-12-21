"""화상 상담의 권한·시간·방식·방 비밀을 두 저장소에서 확인해요."""

from db.seeds.pii import seed_event_query
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from db.seeds.pii import seed_text
from sqlalchemy import text

from app.core.field_crypto import encrypt
from app import backend
from app.core import consultation_video as rules
from app.core.auth import CurrentUser, current_user
from app.core.config import load_settings
from app.main import app
from app.mock import seed, store
from tests.integration.api.test_consultation_reminders import NOW, booking

BASE = "/api/v1/consultations"


@pytest.fixture(params=["mock", "db"])
def video(request, monkeypatch):
    if request.param == "db":
        engine = request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.consultations import video as module
        from app.modules.requests import requests
    else:
        engine, users = None, store
        from app.mock import consultation_video as module, request_actions as requests
    for name, value in {"users": users, "consultation_video": module, "request_actions": requests}.items():
        monkeypatch.setattr(backend, name, value)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(module, "datetime", Clock, raising=False)
    monkeypatch.setattr(store, "now", lambda: NOW)
    monkeypatch.setattr(rules, "settings", replace(rules.settings, video_provider="mock"))
    return SimpleNamespace(engine=engine, module=module)


def saved(ctx, bid):
    if ctx.engine is None:
        return store.state().bookings[bid].__dict__.copy()
    with ctx.engine.connect() as c:
        return dict(c.execute(seed_text(c, "SELECT * FROM consultation_bookings WHERE id=:id", reads=('consultation_bookings.video_room',)), {"id": bid}).mappings().one())


def audit(ctx, action):
    if ctx.engine is None:
        return [e.__dict__ for e in store.state().events if e.action == action]
    with ctx.engine.connect() as c:
        return list(c.execute(seed_event_query(c, """SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at,daily_note_id FROM events WHERE action=:action ORDER BY id"""), {"action": action}).mappings())


def mode(client, auth, bid, value="video"):
    return client.patch(f"{BASE}/{bid}/mode", headers=auth, json={"mode": value})


def test_join_participants_denials_and_foreign_org_audit(video, client, teacher, parent, director, teacher_other, parent_other):
    bid, _ = booking(video, NOW+timedelta(minutes=5))
    assert mode(client, teacher, bid).status_code == 200
    for auth in (teacher, parent, parent):
        assert client.post(f"{BASE}/{bid}/join", headers=auth).status_code == 200
    assert [e["actor_id"] for e in audit(video, "consultation_joined")] == [seed.TEACHER, seed.PARENT, seed.PARENT]
    for auth in (director, teacher_other, parent_other):
        response = client.post(f"{BASE}/{bid}/join", headers=auth)
        assert response.status_code == 403, response.text
    assert len(audit(video, "permission_denied")) == 3
    foreign = uuid4()
    if video.engine:
        with video.engine.begin() as c:
            c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"), {"id": foreign})
            c.execute(text("INSERT INTO users(id,org_id,role,display_name,login_id,password_hash) VALUES (:id,:org,'teacher',:_pii_name,:login,'[TEST]')"), {**({"id": foreign, "org": foreign, "login": str(foreign)}), '_pii_name': encrypt('[TEST] 교사', field='users.display_name')})
    app.dependency_overrides[current_user] = lambda: CurrentUser(id=foreign, org_id=foreign, role="teacher")
    try:
        for path in (bid, uuid4()):
            assert client.post(f"{BASE}/{path}/join").status_code == 404
        denied = audit(video, "permission_denied")[-2:]
        assert all(e["request_id"] is None and e["org_id"] == foreign for e in denied)
    finally:
        app.dependency_overrides.pop(current_user)
    assert client.post(f"{BASE}/{bid}/join").status_code == 401


def test_join_window_and_booking_state(video):
    user = CurrentUser(id=seed.TEACHER, org_id=seed.ORG, role="teacher")
    for start, status, expected in (
        (NOW+timedelta(minutes=10), "confirmed", 200),
        (NOW+timedelta(minutes=10, microseconds=1), "confirmed", 409),
        (NOW-timedelta(minutes=60), "confirmed", 200),
        (NOW-timedelta(minutes=60, microseconds=1), "confirmed", 409),
        (NOW+timedelta(days=1), "cancelled", 409),
        (NOW+timedelta(days=2), "done", 409),
    ):
        bid, _ = booking(video, start, status=status)
        if video.engine:
            with video.engine.begin() as c:
                c.execute(seed_text(c, "UPDATE consultation_bookings SET mode='video',video_room=:room WHERE id=:id", writes={'room': 'consultation_bookings.video_room'}),
                          {"id": bid, "room": rules.new_room()})
        else:
            b = store.state().bookings[bid]
            b.mode, b.video_room = "video", rules.new_room()
        if expected == 200:
            result = video.module.join(user, bid, now=NOW)
            assert result["opens_at"] == start-timedelta(minutes=10)
            assert result["closes_at"] == start+timedelta(minutes=60)
        else:
            from app.core.errors import ApiError
            with pytest.raises(ApiError) as error:
                video.module.join(user, bid, now=NOW)
            assert error.value.status == 409
        if video.engine:
            with video.engine.begin() as c:
                c.execute(text("UPDATE consultation_bookings SET status='done' WHERE id=:id"), {"id": bid})


def test_mode_round_trip_notice_idempotence_and_secret(video, client, teacher, parent):
    bid, rid = booking(video, NOW+timedelta(minutes=5))
    assert saved(video, bid)["mode"] == "in_person"
    assert client.post(f"{BASE}/{bid}/join", headers=parent).status_code == 409
    first = None
    for value in ("video", "video", "in_person", "in_person", "video"):
        assert mode(client, teacher, bid, value).json() == {"id": str(bid), "mode": value}
        current = saved(video, bid)
        if value == "in_person":
            assert current["video_room"] is None
            assert client.post(f"{BASE}/{bid}/join", headers=parent).status_code == 409
        elif first is None:
            first = current["video_room"]
    room = saved(video, bid)["video_room"]
    assert room != first and len(room) >= 32 and str(bid) not in room
    detail = client.get(f"/api/v1/requests/{rid}", headers=parent)
    assert detail.json()["consultation"]["booking"]["mode"] == "video"
    assert room not in detail.text
    if video.engine:
        with video.engine.connect() as c:
            rows = list(c.execute(seed_text(c, "SELECT * FROM notifications WHERE request_id=:id ORDER BY id", reads=('notifications.title', 'notifications.body')), {"id": rid}).mappings())
    else:
        rows = [n.__dict__ for n in store.state().notifications.values() if n.request_id == rid]
    assert len(rows) == 3 and all(n["recipient_id"] == seed.PARENT for n in rows)
    assert [n["body"] for n in rows] == [rules.mode_message(v) for v in ("video", "in_person", "video")]
    assert len(audit(video, "consultation_mode_changed")) == 3
    assert all(room not in str(e["detail"]) for e in audit(video, "consultation_mode_changed"))


def test_mode_only_booking_teacher_before_start(video, client, teacher, parent, director, teacher_other):
    bid, _ = booking(video, NOW+timedelta(minutes=5))
    for auth in (parent, director, teacher_other):
        assert mode(client, auth, bid).status_code == 403
    assert len(audit(video, "permission_denied")) == 3
    assert mode(client, teacher, bid, "telephone").status_code == 422
    assert saved(video, bid)["mode"] == "in_person"
    assert mode(client, teacher, uuid4()).status_code == 404
    if video.engine:
        with video.engine.begin() as c:
            c.execute(text("UPDATE consultation_bookings SET status='cancelled' WHERE id=:id"), {"id": bid})
    for start, status in ((NOW, "confirmed"), (NOW+timedelta(days=1), "cancelled"), (NOW+timedelta(days=2), "done")):
        other, _ = booking(video, start, status=status)
        assert mode(client, teacher, other).status_code == 409


def test_other_guardian_and_removed_guardian(video, client, teacher, parent, parent_other):
    bid, _ = booking(video, NOW+timedelta(minutes=5))
    assert mode(client, teacher, bid).status_code == 200
    if video.engine:
        with video.engine.begin() as c:
            c.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'father')"),
                      {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT_OTHER})
            c.execute(text("DELETE FROM child_guardians WHERE child_id=:child AND user_id=:user"),
                      {"child": seed.CHILD, "user": seed.PARENT})
    else:
        store.state().children[seed.CHILD].guardian_ids = [seed.PARENT_OTHER]
    assert client.post(f"{BASE}/{bid}/join", headers=parent_other).status_code == 200
    assert client.post(f"{BASE}/{bid}/join", headers=parent).status_code == 403


def test_provider_switch_keeps_room_and_validates_configuration(video, client, teacher, monkeypatch):
    bid, _ = booking(video, NOW+timedelta(minutes=5))
    assert mode(client, teacher, bid).status_code == 200
    room = saved(video, bid)["video_room"]
    for provider, base in (("mock", "/mock/consultations/"), ("jitsi", "https://meet.jit.si/")):
        monkeypatch.setenv("VIDEO_PROVIDER", provider)
        monkeypatch.setattr(rules, "settings", load_settings())
        result = client.post(f"{BASE}/{bid}/join", headers=teacher).json()
        assert set(result) == {"room_url", "provider", "opens_at", "closes_at"}
        assert result["provider"] == provider and result["room_url"] == base+room
    monkeypatch.setenv("VIDEO_PROVIDER", "unknown")
    with pytest.raises(ValueError, match="VIDEO_PROVIDER"):
        load_settings()


def test_own_jitsi_gives_each_participant_a_room_bound_entry_token(video, client, teacher, parent, monkeypatch):
    import jwt
    bid, _ = booking(video, NOW+timedelta(minutes=5))
    assert mode(client, teacher, bid).status_code == 200
    room, secret = saved(video, bid)["video_room"], "[TEST] jitsi-secret-32-bytes-minimum!!"
    for key, value in (("VIDEO_PROVIDER", "jitsi"), ("JITSI_URL", "https://meet.example.test/"),
                       ("JITSI_APP_ID", "yuchion"), ("JITSI_APP_SECRET", secret)):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(rules, "settings", load_settings())
    for auth, moderator, name in ((teacher, True, "담임 선생님"), (parent, False, "보호자")):
        result = client.post(f"{BASE}/{bid}/join", headers=auth).json()
        base, token = result["room_url"].split("?jwt=")
        assert base == "https://meet.example.test/" + room
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience="jitsi", issuer="yuchion",
                            options={"verify_exp": False, "verify_nbf": False})  # 시험은 고정 시각이라 서명·칸만 봐요
        assert claims["room"] == room and claims["context"]["user"]["moderator"] is moderator
        assert claims["context"]["user"]["name"] == name
        assert claims["exp"] == int(datetime.fromisoformat(result["closes_at"]).timestamp())
    for key, value, word in (("JITSI_APP_SECRET", "short", "JITSI_APP"), ("JITSI_APP_ID", "", "JITSI_APP"),
                             ("JITSI_URL", "http://meet.example.test", "JITSI_URL")):
        with monkeypatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(ValueError, match=word):
                load_settings()
