"""번호 확인·가입·다중 소속 로그인을 모의·임시 DB에서 같은 장면으로 시험해요."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import text

from app import backend
from app.core import signup
from app.core.account_auth import issue_kakao_link_token, issue_phone_token
from app.core.config import settings
from app.core.users import password_matches
from app.mock import seed, store

BASE = "/api/v1"
PHONE = "01012345678"
PASSWORD = "[TEST] password"


@pytest.fixture(autouse=True, params=["mock", "db"])
def account_backend(request, monkeypatch):
    if request.param == "db":
        engine = request.getfixturevalue("seeded_db")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM accounts"))
            connection.execute(text("DELETE FROM phone_verifications"))
        from app.core import users
        from app.modules.accounts import accounts
        from app.modules.consents import consents
    else:
        from app.mock import accounts, consents
        users = store
    for name, value in (("accounts", accounts), ("users", users), ("consents", consents)):
        monkeypatch.setattr(backend, name, value)
    return request.param


def post(client, path, body, token=None):
    return client.post(BASE + path, json=body, headers={"Authorization": "Bearer " + token} if token else {})


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def phone_token(client, phone=PHONE):
    sent = post(client, "/auth/phone/start", {"phone": phone})
    assert sent.status_code == 202, sent.text
    verified = post(client, "/auth/phone/verify", {"phone": phone, "code": sent.json()["dev_code"]})
    assert verified.status_code == 200, verified.text
    return verified.json()["phone_token"]


def register(client, phone=PHONE, **values):
    response = post(client, "/auth/signup", {"phone_token": phone_token(client, phone),
                    "display_name": "[가상] 가입자", "password": PASSWORD, **values})
    assert response.status_code == 201, response.text
    return response.json()


def login(client, phone=PHONE, password=PASSWORD):
    return post(client, "/auth/login", {"login_id": phone, "password": password})


def change(account_backend, table, row_id, **values):
    if account_backend == "mock":
        row = getattr(store.state(), table)[row_id]
        for key, value in values.items():
            setattr(row, key, value)
    else:
        from app.core.db import transaction
        with transaction() as connection:
            # 표·열 이름은 이 파일 안의 고정 호출만 써요.
            setters = ",".join(f"{key}=:{key}" for key in values)
            connection.execute(text(f"UPDATE {table} SET {setters} WHERE id=:id"), {"id": row_id, **values})


def verification(account_backend):
    if account_backend == "mock":
        return max(store.state().phone_verifications.values(), key=lambda r: r.created_at)
    from app.core.db import transaction
    with transaction() as connection:
        return signup.PhoneVerification(**connection.execute(text(
            "SELECT * FROM phone_verifications ORDER BY created_at DESC LIMIT 1")).mappings().one())


def member(account_backend, account_id, role="teacher", *, other_org=False, active=True):
    user_id, org_id = uuid4(), uuid4() if other_org else seed.ORG
    if account_backend == "mock":
        store.state().organizations.setdefault(org_id, {"name": "[가상] 다른 원"})
        store.state().users[user_id] = store.User(user_id, org_id, role, None, None, "[가상] 소속",
                                                is_active=active, account_id=UUID(account_id))
    else:
        from app.core.db import transaction
        with transaction() as connection:
            if other_org:
                connection.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[가상] 다른 원')"), {"id": org_id})
            connection.execute(text("""
                INSERT INTO users(id,org_id,role,display_name,account_id,is_active)
                VALUES (:id,:org,:role,'[가상] 소속',:account,:active)
            """), {"id": user_id, "org": org_id, "role": role, "account": UUID(account_id), "active": active})
    return str(user_id)


def test_signup_accounts_complete_registration_and_empty_membership_login(client):
    body = register(client, "010-1234-5678")
    assert set(body) == {"account_token", "account", "memberships", "pending_invites"}
    assert body["account"]["phone"] == PHONE and body["memberships"] == [] and body["pending_invites"] == 0
    account = backend.accounts.get_account(UUID(body["account"]["id"]))
    assert password_matches(account.password_hash, PASSWORD)
    assert account.password_hash.startswith("$argon2id$") and account.phone_verified_at is not None
    result = login(client, "(010) 1234 5678")
    assert result.status_code == 200, result.text
    assert result.json()["access_token"] is None and result.json()["user"] is None
    assert result.json()["account"] == body["account"] and result.json()["memberships"] == []
    error(client.get(BASE + "/me", headers={"Authorization": "Bearer " + body["account_token"]}), 401, "UNAUTHENTICATED")
    error(login(client, password="wrong"), 401, "UNAUTHENTICATED")
    error(login(client, "01099999999"), 401, "UNAUTHENTICATED")


@pytest.mark.parametrize("phone", ["01112345678", "010123", "010１２３４５６７８"])
def test_signup_accounts_invalid_phone(client, phone):
    error(post(client, "/auth/phone/start", {"phone": phone}), 422, "VALIDATION_FAILED")
    error(post(client, "/auth/phone/verify", {"phone": phone, "code": "123456"}), 422, "VALIDATION_FAILED")


def test_signup_accounts_resend_hash_expiry_and_consumed_code(client, account_backend, monkeypatch):
    codes = iter(["000123", "000456"])
    monkeypatch.setattr(signup, "new_phone_code", lambda: next(codes))
    first = post(client, "/auth/phone/start", {"phone": PHONE}).json()["dev_code"]
    row = verification(account_backend)
    assert row.code_hash != first and signup.verify_code(first, row.code_hash, purpose=f"signup:{PHONE}")
    assert row.expires_at - row.created_at == timedelta(minutes=5)
    second = post(client, "/auth/phone/start", {"phone": PHONE}).json()["dev_code"]
    error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": first}), 422, "CODE_INVALID")
    assert verification(account_backend).attempts == 1
    result = post(client, "/auth/phone/verify", {"phone": PHONE, "code": second})
    assert result.status_code == 200
    assert verification(account_backend).verified_at is not None
    assert post(client, "/auth/phone/verify", {"phone": PHONE, "code": second}).status_code == 422


def test_signup_accounts_expired_and_missing_code(client, account_backend, monkeypatch):
    error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": "000000"}), 422, "CODE_INVALID")
    code = post(client, "/auth/phone/start", {"phone": PHONE}).json()["dev_code"]
    at = verification(account_backend).expires_at
    monkeypatch.setattr(signup, "now", lambda: at)
    error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": code}), 422, "CODE_EXPIRED")


def test_signup_accounts_fifth_wrong_code_is_persisted_and_locked(client, account_backend):
    code = post(client, "/auth/phone/start", {"phone": PHONE}).json()["dev_code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": wrong}), 422, "CODE_INVALID")
    error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": wrong}), 429, "LOCKED")
    assert verification(account_backend).attempts == 5
    error(post(client, "/auth/phone/verify", {"phone": PHONE, "code": code}), 429, "LOCKED")
    assert phone_token(client)


def test_signup_accounts_parallel_rate_limit_and_hour_rollover(client, account_backend, monkeypatch):
    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(lambda _: post(client, "/auth/phone/start", {"phone": PHONE}).status_code, range(6)))
    assert sorted(statuses) == [202] * 5 + [429]
    at = verification(account_backend).created_at + timedelta(hours=1, seconds=1)
    monkeypatch.setattr(signup, "now", lambda: at)
    assert post(client, "/auth/phone/start", {"phone": PHONE}).status_code == 202


@pytest.mark.parametrize("values", [{"password": None}, {"password": "short"}, {"display_name": "   "}])
def test_signup_accounts_missing_credentials_and_blank_name(client, values):
    error(post(client, "/auth/signup", {"phone_token": issue_phone_token(PHONE),
               "display_name": "[가상] 이름", "password": PASSWORD, **values}), 422, "VALIDATION_FAILED")


@pytest.mark.parametrize("token_kind", ["broken", "account", "expired", "kakao"])
def test_signup_accounts_rejects_wrong_phone_tokens(client, token_kind):
    token = issue_phone_token(PHONE)
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    if token_kind == "broken":
        token = "broken"
    else:
        claims.update({"exp": 0} if token_kind == "expired" else {"kind": token_kind})
        token = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    error(post(client, "/auth/signup", {"phone_token": token, "display_name": "[가상] 이름", "password": PASSWORD}),
          401, "UNAUTHENTICATED")


def test_signup_accounts_duplicate_phone_and_kakao_credentials(client):
    first = register(client, password=None, kakao_link_token=issue_kakao_link_token("[TEST] kakao", "[가상] 이름"))
    assert first["account"]["phone"] == PHONE
    error(login(client), 401, "UNAUTHENTICATED")
    body = {"phone_token": issue_phone_token(PHONE), "display_name": "[가상] 이름", "password": PASSWORD}
    error(post(client, "/auth/signup", body), 409, "PHONE_TAKEN")
    error(post(client, "/auth/signup", {**body, "phone_token": issue_phone_token("01012345679"),
          "kakao_link_token": issue_kakao_link_token("[TEST] kakao", "[가상] 이름")}), 409, "KAKAO_TAKEN")
    error(post(client, "/auth/signup", {**body, "phone_token": issue_phone_token("01012345679"),
          "kakao_link_token": issue_phone_token(PHONE)}), 401, "UNAUTHENTICATED")
    error(post(client, "/auth/signup", {**body, "phone_token": issue_phone_token("01012345679"),
          "kakao_link_token": ""}), 401, "UNAUTHENTICATED")


def test_signup_accounts_multiple_memberships_switch_remembers_last_and_blocks_other_accounts(client, account_backend):
    person = register(client)
    aid, token = person["account"]["id"], person["account_token"]
    one = member(account_backend, aid)
    two = member(account_backend, aid, "parent", other_org=True)
    member(account_backend, aid, "director", active=False)
    another = register(client, "01012345679")
    outsider = member(account_backend, another["account"]["id"], "parent")
    body = login(client).json()
    assert body["user"]["id"] == min(one, two)
    assert {m["user_id"] for m in body["memberships"]} == {one, two}
    assert all(set(m) == {"user_id", "org_id", "org_name", "role"} for m in body["memberships"])
    selected = post(client, "/auth/switch", {"user_id": two}, token)
    assert selected.status_code == 200, selected.text
    assert selected.json()["user"]["role"] == "parent"
    claims = jwt.decode(selected.json()["access_token"], settings.jwt_secret, algorithms=["HS256"])
    assert set(claims) == {"sub", "org", "role", "ver", "iat", "exp"} and claims["sub"] == two
    assert login(client).json()["user"]["id"] == two
    headers = {"Authorization": "Bearer " + selected.json()["access_token"]}
    me = client.get(BASE + "/me", headers=headers)
    assert me.status_code == 200 and me.json()["memberships"] == selected.json()["memberships"]
    switched = post(client, "/auth/switch", {"user_id": one}, selected.json()["access_token"])
    assert switched.status_code == 200 and switched.json()["user"]["id"] == one
    assert switched.json()["user"]["consents_complete"] is False
    for user_id in (outsider, str(seed.TEACHER), str(uuid4())):
        error(post(client, "/auth/switch", {"user_id": user_id}, token), 404, "NOT_FOUND")
    change(account_backend, "users", UUID(two), is_active=False)
    error(post(client, "/auth/switch", {"user_id": two}, token), 404, "NOT_FOUND")
    assert len(login(client).json()["memberships"]) == 1
    change(account_backend, "accounts", UUID(aid), token_version=1)
    error(post(client, "/auth/switch", {"user_id": one}, token), 401, "UNAUTHENTICATED")
    change(account_backend, "accounts", UUID(aid), is_active=False)
    error(login(client), 401, "UNAUTHENTICATED")
    error(post(client, "/auth/switch", {"user_id": one}, switched.json()["access_token"]), 401, "UNAUTHENTICATED")


def test_signup_accounts_pending_invites_excludes_used_revoked_expired_and_other_numbers(client, account_backend):
    for values in ({}, {"used_at": signup.now()}, {"revoked_at": signup.now()},
                   {"expires_at": signup.now() - timedelta(seconds=1)}, {"phone": "01099999999"}):
        row = {"id": uuid4(), "phone": PHONE, "expires_at": signup.now() + timedelta(days=7),
               "used_at": None, "revoked_at": None, **values}
        if account_backend == "mock":
            store.state().invites[row["id"]] = row
        else:
            from app.core.db import transaction
            with transaction() as connection:
                connection.execute(text("""
                    INSERT INTO invites(id,org_id,kind,phone,code_hash,expires_at,created_by,used_at,revoked_at)
                    VALUES (:id,:org,'teacher',:phone,:hash,:expires_at,:teacher,:used_at,:revoked_at)
                """), {**row, "org": seed.ORG, "hash": str(row["id"]), "teacher": seed.DIRECTOR})
    assert register(client)["pending_invites"] == 1


def test_signup_accounts_switch_requires_account_or_linked_membership(client, teacher):
    for token in (None, teacher["Authorization"].removeprefix("Bearer "), issue_phone_token(PHONE),
                  issue_kakao_link_token("[TEST] id", "[가상] 이름")):
        error(post(client, "/auth/switch", {"user_id": str(seed.TEACHER)}, token), 401, "UNAUTHENTICATED")
