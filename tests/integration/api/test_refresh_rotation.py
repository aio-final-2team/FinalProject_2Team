"""[TEST] 재발급 토큰은 한 번 쓰면 다음 토큰으로 바뀌고, 옛 토큰을 한참 뒤 다시 쓰면 로그인 묶음이 끊겨요."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from sqlalchemy import text

from app.core import account_auth
from app.core.config import settings
from app.mock import seed, store
from tests.integration.api.test_signup_accounts import (  # noqa: F401  (account_backend는 mock·DB 둘 다 돌리는 fixture예요)
    account_backend, change, error, login, member, post, register)


def claims(token):
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def refresh(client, token):
    return post(client, "/auth/refresh", {"refresh_token": token})


def first_login(client):
    return login(client, "teacher01", "demo1234").json()["refresh_token"]


def age(account_backend, jti, seconds):
    """토큰을 쓴 시각을 과거로 밀어 시간이 지난 것처럼 만든다(토큰 iat는 건드리지 않아요)."""
    if account_backend == "mock":
        row = store.state().refresh_tokens[jti]
        row["used_at"] -= timedelta(seconds=seconds)
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE refresh_tokens SET used_at=used_at-make_interval(secs=>:s) WHERE id=:id"),
                               {"id": jti, "s": seconds})


def rows(account_backend):
    if account_backend == "mock":
        return list(store.state().refresh_tokens.values())
    from app.core.db import transaction
    with transaction() as connection:
        return [dict(r) for r in connection.execute(text("SELECT * FROM refresh_tokens")).mappings()]


def test_a_used_token_becomes_the_next_token_in_the_same_login(client, account_backend):
    first = first_login(client)
    before = claims(first)
    second = refresh(client, first).json()["refresh_token"]
    after = claims(second)
    assert after["fam"] == before["fam"] and after["jti"] != before["jti"]
    third = refresh(client, second).json()["refresh_token"]
    assert claims(third)["fam"] == before["fam"]
    used = {r["id"]: r["used_at"] is not None for r in rows(account_backend)}
    assert used == {before["jti"]: True, after["jti"]: True, claims(third)["jti"]: False}


def test_same_token_again_within_a_minute_is_accepted_with_the_same_next_token(client, account_backend):
    first = first_login(client)
    one = refresh(client, first)
    two = refresh(client, first)  # 응답이 끊겨 앱이 다시 보냈거나 탭이 둘이어도 로그아웃되지 않아요
    assert one.status_code == two.status_code == 200
    assert claims(one.json()["refresh_token"])["jti"] == claims(two.json()["refresh_token"])["jti"]
    assert len(rows(account_backend)) == 2  # 새 행은 늘지 않아요


def test_old_token_hours_later_is_accepted_while_its_successor_was_never_used(client, account_backend):
    """신호가 약한 데서 응답이 끊기고 앱이 꺼졌다가 몇 시간 뒤 켜진 경우"""
    first = first_login(client)
    answered = refresh(client, first).json()["refresh_token"]  # 이 응답은 폰에 도착하지 못했다고 보자
    age(account_backend, claims(first)["jti"], 6 * 3600)
    again = refresh(client, first)
    assert again.status_code == 200
    assert claims(again.json()["refresh_token"])["jti"] == claims(answered)["jti"]
    assert refresh(client, again.json()["refresh_token"]).status_code == 200  # 이어 쓸 수 있어요


def test_old_token_after_its_successor_was_used_cuts_the_whole_login(client, account_backend):
    first = first_login(client)
    second = refresh(client, first).json()["refresh_token"]
    third = refresh(client, second).json()["refresh_token"]  # 이어받은 토큰이 이미 쓰였다
    age(account_backend, claims(first)["jti"], 3600)
    error(refresh(client, first), 401, "UNAUTHENTICATED")
    for token in (second, third):  # 그 묶음의 토큰은 모두 끊겨요
        error(refresh(client, token), 401, "UNAUTHENTICATED")
    assert all(r["revoked_at"] is not None for r in rows(account_backend))
    # 다른 로그인(다른 기기)은 그대로예요
    assert refresh(client, first_login(client)).status_code == 200


def test_thief_using_a_stolen_token_first_is_caught_when_the_real_phone_uses_it(client, account_backend):
    stolen = first_login(client)  # 폰과 도둑이 같은 토큰을 갖고 있다
    by_thief = refresh(client, stolen).json()["refresh_token"]
    refresh(client, by_thief)  # 도둑이 이어받은 토큰까지 먼저 썼다
    age(account_backend, claims(stolen)["jti"], 3600)
    error(refresh(client, stolen), 401, "UNAUTHENTICATED")  # 진짜 폰이 같은 번호를 쓰는 순간 드러난다
    error(refresh(client, by_thief), 401, "UNAUTHENTICATED")


def test_within_the_grace_a_used_successor_is_still_accepted(client, account_backend):
    first = first_login(client)
    second = refresh(client, first).json()["refresh_token"]
    refresh(client, second)  # 다른 탭이 이어받은 토큰을 먼저 썼다
    again = refresh(client, first)  # 60초 안이라 아직 끊지 않아요
    assert again.status_code == 200


def test_token_issued_before_this_release_is_accepted_once_then_follows_the_same_rules(client, account_backend):
    legacy = account_auth.issue_scoped_token("refresh", settings.jwt_refresh_ttl_days * 1440, sub=str(seed.TEACHER), ver=0)
    assert "jti" not in claims(legacy)
    one = refresh(client, legacy)
    assert one.status_code == 200
    renewed = one.json()["refresh_token"]
    assert claims(renewed)["jti"] and claims(renewed)["fam"]
    assert claims(refresh(client, legacy).json()["refresh_token"])["jti"] == claims(renewed)["jti"]  # 같은 토큰 다시: 유예
    refresh(client, renewed)  # 이어받은 토큰이 쓰였다
    age(account_backend, next(r["id"] for r in rows(account_backend) if r["used_at"] and len(r["id"]) == 64), 3600)
    error(refresh(client, legacy), 401, "UNAUTHENTICATED")
    error(refresh(client, renewed), 401, "UNAUTHENTICATED")


def test_two_tabs_refreshing_at_the_same_moment_both_stay_signed_in(client, account_backend):
    first = first_login(client)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: refresh(client, first), range(2)))
    assert [r.status_code for r in results] == [200, 200]
    assert claims(results[0].json()["refresh_token"])["jti"] == claims(results[1].json()["refresh_token"])["jti"]


def test_changed_token_version_still_ends_every_login(client, account_backend):
    first = first_login(client)
    second = refresh(client, first).json()["refresh_token"]
    change(account_backend, "users", seed.TEACHER, token_version=1)
    error(refresh(client, second), 401, "UNAUTHENTICATED")


def test_account_login_rotates_too_and_switch_starts_its_own_login(client, account_backend):
    person = register(client)
    member(account_backend, person["account"]["id"])
    first = login(client).json()["refresh_token"]
    second = refresh(client, first).json()
    assert claims(second["refresh_token"])["fam"] == claims(first)["fam"] and second["account_token"]
    switched = post(client, "/auth/switch", {"user_id": second["user"]["id"]}, second["account_token"]).json()
    assert claims(switched["refresh_token"])["fam"] != claims(first)["fam"]
    assert refresh(client, switched["refresh_token"]).status_code == 200


def test_withdrawing_removes_the_account_refresh_records(client, account_backend):
    person = register(client)
    body = login(client).json()
    refresh(client, body["refresh_token"])
    assert rows(account_backend)
    response = client.request("DELETE", "/api/v1/me", json={"password": "[TEST] password"},
                              headers={"Authorization": "Bearer " + body["account_token"]})
    assert response.status_code == 204, response.text
    assert rows(account_backend) == []
    error(refresh(client, body["refresh_token"]), 401, "UNAUTHENTICATED")


def test_records_hold_ids_and_times_only_never_the_token_text(client, account_backend):
    token = first_login(client)
    refresh(client, token)
    assert all(token not in str(r) for r in rows(account_backend))
    assert all(set(r) >= {"id", "family_id", "expires_at", "used_at", "revoked_at"} for r in rows(account_backend))
