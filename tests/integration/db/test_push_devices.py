"""[TEST] 휴대폰 알림: 기기 토큰 API와, 앱 안 알림을 커밋한 뒤 FCM으로 한 번만 보내는지 실제 PG로 확인해요."""

from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import text

from app import backend
from app.core import media
from app.core.schedule import KST
from app.maintenance import purge_org
from app.mock import seed
from app.modules.accounts import accounts as db_accounts
from app.modules.notifications import delivery, push

BASE = "/api/v1"
NOW = datetime(2026, 12, 1, 10, tzinfo=KST)


class FakeFcm:
    def __init__(self, engine, answers=None):
        self.engine, self.answers, self.sent = engine, answers or {}, []

    def send(self, body):
        message = body["message"]
        # 보낼 때는 앱 안 알림이 이미 커밋되어 있고, 행 잠금도 풀려 있어야 해요.
        if message["data"]["kind"] == "summary":
            self.sent.append(message)
            return self.answers.get(message["token"])
        with self.engine.connect() as connection:
            status = connection.scalar(text("SELECT status FROM notifications WHERE id=:id FOR UPDATE NOWAIT"),
                                       {"id": int(message["data"]["notification_id"])})
            assert status == "sent"
        self.sent.append(message)
        answer = self.answers.get(message["token"])
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def fcm(seeded_db, monkeypatch):
    fake = FakeFcm(seeded_db)
    monkeypatch.setattr(push, "sender", lambda: fake)
    return fake


def device(engine, token, user=seed.PARENT):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO push_devices(token,org_id,user_id,platform) VALUES (:t,:org,:u,'android')"),
                           {"t": token, "org": seed.ORG, "u": user})


def devices(engine):
    with engine.connect() as connection:
        return dict(connection.execute(text("SELECT token,user_id FROM push_devices")).all())


def insert(engine, key, recipient=seed.PARENT, after=NOW, status="pending", sent_at=None, read_at=None):
    with engine.begin() as connection:
        return connection.scalar(text("""
            INSERT INTO notifications(org_id,recipient_id,kind,title,body,dedupe_key,deliver_after,next_attempt_at,
                                      status,sent_at,read_at)
            VALUES (:org,:user,'note_corrected','[TEST] 하늘이 알림장','[TEST] 하늘이가 낮잠을 잤어요',:key,:after,:after,
                    :status,:sent,:read) RETURNING id
        """), {"org": seed.ORG, "user": recipient, "key": key, "after": after, "status": status,
               "sent": sent_at, "read": read_at})


def login(client, who):
    result = client.post(BASE + "/auth/login", json={"login_id": who, "password": "demo1234"})
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def test_token_moves_to_new_account_and_only_owner_can_remove(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(backend, "push_devices", push)
    parent, teacher = login(db_client, "parent01"), login(db_client, "teacher01")
    put = lambda who, body: db_client.put(BASE + "/push/devices", headers=who, json=body).status_code
    remove = lambda who, token: db_client.post(BASE + "/push/devices/remove", headers=who, json={"token": token}).status_code
    assert put(parent, {"token": "[TEST] phone", "platform": "android"}) == 204
    assert devices(seeded_db) == {"[TEST] phone": seed.PARENT}
    assert put(teacher, {"token": "[TEST] phone", "platform": "android"}) == 204  # 같은 폰에서 계정을 바꿈
    assert devices(seeded_db) == {"[TEST] phone": seed.TEACHER}
    assert remove(parent, "[TEST] phone") == 204 and devices(seeded_db) == {"[TEST] phone": seed.TEACHER}
    assert remove(teacher, "[TEST] phone") == 204 and devices(seeded_db) == {}
    assert remove(teacher, "[TEST] none") == 204
    for body in ({"token": ""}, {"token": "x" * 4097}, {"token": "t", "platform": "ios"}, {"token": "t", "x": 1}):
        assert put(parent, body) == 422
    assert db_client.put(BASE + "/push/devices", json={"token": "t"}).status_code == 401


def test_push_goes_once_and_skips_deferred_old_read_and_inactive(seeded_db, fcm):
    device(seeded_db, "[TEST] parent")
    device(seeded_db, "[TEST] other", seed.PARENT_OTHER)
    fresh = insert(seeded_db, "[TEST] fresh")
    insert(seeded_db, "[TEST] deferred", after=NOW + timedelta(hours=1))
    insert(seeded_db, "[TEST] old", status="sent", sent_at=NOW - timedelta(minutes=61))
    insert(seeded_db, "[TEST] read", read_at=NOW)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": seed.PARENT_OTHER})
    insert(seeded_db, "[TEST] inactive", recipient=seed.PARENT_OTHER, status="sent", sent_at=NOW)
    assert delivery.deliver_pending(NOW) == 2  # fresh·read는 앱 안에는 가요
    assert [(m["token"], m["data"]) for m in fcm.sent] == [
        ("[TEST] parent", {"notification_id": str(fresh), "kind": "note_corrected"})]
    assert fcm.sent[0]["notification"] == {"title": "알림장이 고쳐졌어요", "body": "유치온에서 확인해 주세요."}
    assert delivery.deliver_pending(NOW + timedelta(minutes=1)) == 0
    assert push.send_recent(NOW + timedelta(minutes=2)) == 0
    assert len(fcm.sent) == 1  # 두 번 가지 않고, 미룬 알림은 아직 안 가요


def test_overlapping_calm_notifications_become_one(seeded_db, fcm):
    """밤에 쌓인 알림이 아침에 몰려도 한 번만 울려요. 급한 것은 묶지 않고, 다른 사람 것과 섞이지 않아요."""
    device(seeded_db, "[TEST]phone")
    device(seeded_db, "[TEST]teacher", seed.TEACHER)
    calm = [insert(seeded_db, f"calm{i}", status="sent", sent_at=NOW) for i in range(3)]
    urgent = [insert(seeded_db, f"urgent{i}", status="sent", sent_at=NOW) for i in range(2)]
    alone = insert(seeded_db, "alone", recipient=seed.TEACHER, status="sent", sent_at=NOW)
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE notifications SET kind='care_requested' WHERE id=ANY(:ids)"), {"ids": urgent})
    assert push.send_recent(NOW) == 4
    got = [(m["token"], m["data"]["notification_id"], m["notification"]["title"]) for m in fcm.sent]
    assert {(t, n) for t, n, _ in got} == {("[TEST]phone", str(i)) for i in urgent} | {
        ("[TEST]phone", "0"), ("[TEST]teacher", str(alone))}
    assert next(title for _, n, title in got if n == "0") == f"새 알림이 {len(calm)}개 있어요"
    assert push.send_recent(NOW) == 0


def test_dead_token_is_removed_but_denied_or_a_wave_of_invalid_is_kept(seeded_db, fcm):
    for token in ("dead", "bad", "denied", "live"):
        device(seeded_db, f"[TEST] {token}")
    fcm.answers = {"[TEST] dead": "UNREGISTERED", "[TEST] bad": "INVALID_TOKEN", "[TEST] denied": "PERMISSION_DENIED"}
    insert(seeded_db, "[TEST] one")
    assert delivery.deliver_pending(NOW) == 1
    assert sorted(m["token"] for m in fcm.sent) == ["[TEST] bad", "[TEST] dead", "[TEST] denied", "[TEST] live"]
    assert set(devices(seeded_db)) == {"[TEST] denied", "[TEST] live"}
    # 한꺼번에 모두 INVALID_ARGUMENT면 우리 글이 틀렸을 수 있어서 기기를 지우지 않아요.
    for token in ("w1", "w2", "w3"):
        device(seeded_db, f"[TEST] {token}", seed.PARENT_OTHER)
        fcm.answers[f"[TEST] {token}"] = "INVALID_TOKEN"
    insert(seeded_db, "[TEST] wave", recipient=seed.PARENT_OTHER)
    assert delivery.deliver_pending(NOW) == 1
    assert {"[TEST] w1", "[TEST] w2", "[TEST] w3"} <= set(devices(seeded_db))


def test_google_errors_never_block_in_app_notifications(seeded_db, fcm, monkeypatch):
    device(seeded_db, "[TEST] boom")
    fcm.answers = {"[TEST] boom": RuntimeError("[TEST] google down")}
    first = insert(seeded_db, "[TEST] first")
    assert delivery.deliver_pending(NOW) == 1
    # 열쇠가 깨져 있어도(전송기를 못 만듦) 앱 안 알림은 그대로 가요.
    monkeypatch.setattr(push, "sender", lambda: (_ for _ in ()).throw(ValueError("[TEST] bad key")))
    second = insert(seeded_db, "[TEST] second")
    assert delivery.deliver_pending(NOW) == 1
    with seeded_db.connect() as connection:
        assert connection.execute(text("SELECT id,status FROM notifications WHERE id IN (:a,:b) ORDER BY id"),
                                  {"a": first, "b": second}).all() == [(first, "sent"), (second, "sent")]


def test_time_limit_releases_only_untried_notifications(seeded_db, fcm, monkeypatch):
    clock = type("Clock", (), {"t": 0.0, "monotonic": lambda self: self.t, "sleep": lambda self, s: None})()
    monkeypatch.setattr(push, "time", clock)
    real_send = fcm.send
    def slow(body):
        clock.t += 100  # 첫 기기에서 한 번에 쓸 시간을 다 써요
        return real_send(body)
    fcm.send = slow
    device(seeded_db, "[TEST] a1")
    device(seeded_db, "[TEST] a2")
    device(seeded_db, "[TEST] b", seed.PARENT_OTHER)
    first, second = insert(seeded_db, "[TEST] first"), insert(seeded_db, "[TEST] second", recipient=seed.PARENT_OTHER)
    assert delivery.deliver_pending(NOW) == 2 and [m["token"] for m in fcm.sent] == ["[TEST] a1"]
    with seeded_db.connect() as connection:
        pushed = dict(connection.execute(text("SELECT id,pushed_at IS NOT NULL FROM notifications WHERE id IN (:a,:b)"),
                                         {"a": first, "b": second}).all())
    assert pushed == {first: True, second: False}  # 한 기기라도 시도한 알림은 그대로, 못 보낸 알림만 풀어요
    clock.t = 0.0
    assert push.send_recent(NOW + timedelta(minutes=1)) == 1
    assert [m["token"] for m in fcm.sent] == ["[TEST] a1", "[TEST] b"]


def test_no_key_means_no_calls_and_nothing_claimed(seeded_db, monkeypatch):
    monkeypatch.delenv("FCM_SERVICE_ACCOUNT_B64", raising=False)
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("[TEST] 외부 호출"))
    device(seeded_db, "[TEST] parent")
    nid = insert(seeded_db, "[TEST] quiet")
    assert delivery.deliver_pending(NOW) == 1
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT pushed_at FROM notifications WHERE id=:id"), {"id": nid}) is None


def test_withdraw_and_org_purge_are_not_blocked_by_devices(seeded_db, tmp_path, monkeypatch):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    with seeded_db.begin() as connection:
        account = connection.scalar(text("""INSERT INTO accounts(phone,phone_verified_at,display_name,kakao_id)
            VALUES ('01099990002',now(),'[TEST] 탈퇴할 사람','[TEST] push') RETURNING id"""))
        connection.execute(text("UPDATE users SET account_id=:a WHERE id=:u"), {"a": account, "u": seed.TEACHER_AIDE})
    device(seeded_db, "[TEST] aide", seed.TEACHER_AIDE)
    device(seeded_db, "[TEST] parent")
    db_accounts.withdraw(account)
    assert devices(seeded_db) == {"[TEST] parent": seed.PARENT}
    assert purge_org.purge(seed.ORG, apply=True)["counts"]["push_devices"] == 1
    assert devices(seeded_db) == {}
