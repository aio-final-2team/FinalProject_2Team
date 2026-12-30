"""기존 인증 시험과 DB 계정 검증을 같은 HTTP 호출로 실행한다."""

from datetime import timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import text

from app import backend
from app.core.auth import issue_token
from app.core.config import settings
from app.mock import seed, store

BASE = "/api/v1"


@pytest.fixture(autouse=True, params=["mock", "db"])
def auth_backend(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.accounts import accounts
        monkeypatch.setattr(backend, "users", users)
    else:
        from app.mock import accounts
        monkeypatch.setattr(backend, "users", store)
    monkeypatch.setattr(backend, "accounts", accounts)
    return request.param


def change_user(auth_backend, user_id, **values):
    if auth_backend == "mock":
        for name, value in values.items():
            setattr(store.get_user(user_id), name, value)
    else:
        from app.core.db import transaction
        with transaction() as connection:
            # 칸 이름은 이 파일의 고정 호출에서만 온다.
            assignments = ", ".join(f"{name}=:{name}" for name in values)
            connection.execute(text(f"UPDATE users SET {assignments} WHERE id=:id"),
                               {"id": user_id, **values})


def test_missing_token_is_401(client):
    res = client.get(BASE + "/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_me_gives_teacher_classrooms_and_parent_children(client, teacher, parent):
    assert client.get(BASE + "/me", headers=teacher).json()["user"]["classroom_ids"] == [str(seed.CLASS_STAR)]
    assert [c["id"] for c in client.get(BASE + "/me", headers=parent).json()["children"]] == [str(seed.CHILD)]


@pytest.mark.parametrize("mutation", ["expired", "version", "inactive", "org", "role", "signature",
                                      "missing_exp", "missing_ver", "missing_sub", "missing_org",
                                      "missing_role", "missing_iat", "bad_sub", "bad_sub_string",
                                      "null_sub", "number_sub", "unknown_user"])
def test_auth_rejects_invalid_claims(client, mutation, auth_backend):
    user = backend.users.get_user(seed.TEACHER)
    claims = jwt.decode(issue_token(user), settings.jwt_secret, algorithms=["HS256"])
    if mutation == "expired":
        claims["exp"] = 0
    elif mutation == "version":
        change_user(auth_backend, user.id, token_version=user.token_version + 1)
    elif mutation == "inactive":
        change_user(auth_backend, user.id, is_active=False)
    elif mutation == "org":
        claims["org"] = str(uuid4())
    elif mutation == "role":
        claims["role"] = "director"
    elif mutation.startswith("missing_"):
        claims.pop(mutation.removeprefix("missing_"))
    elif mutation == "bad_sub":
        claims["sub"] = ["not-a-uuid"]
    elif mutation == "bad_sub_string":
        claims["sub"] = "not-a-uuid"
    elif mutation == "null_sub":
        claims["sub"] = None
    elif mutation == "number_sub":
        claims["sub"] = 123
    elif mutation == "unknown_user":
        claims["sub"] = str(uuid4())
    key = "wrong-signature-key-32-characters-long" if mutation == "signature" else settings.jwt_secret
    token = jwt.encode(claims, key, algorithm="HS256")
    response = client.get(BASE + "/me", headers={"Authorization": "Bearer " + token})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("error_type", [TypeError, AttributeError, KeyError, ValueError])
def test_account_storage_bug_is_500_instead_of_401(client, teacher, monkeypatch, error_type):
    def broken_storage(user_id):
        assert user_id == seed.TEACHER
        raise error_type("[TEST] storage bug")

    monkeypatch.setattr(backend.users, "get_user", broken_storage)
    response = client.get(BASE + "/me", headers={**teacher, "X-Request-ID": "storage-bug"})
    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "INTERNAL_ERROR", "message": "잠시 뒤 다시 시도해 주세요.",
        "trace_id": "storage-bug", "details": {}}


@pytest.mark.parametrize("login_id,password", [("missing", "demo1234"), ("teacher01", "wrong")])
def test_bad_login_has_common_error(client, login_id, password):
    response = client.post(BASE + "/auth/login", json={"login_id": login_id, "password": password},
                           headers={"X-Request-ID": "auth-failed"})
    assert response.status_code == 401
    assert response.json()["error"] == {
        "code": "UNAUTHENTICATED", "message": "아이디나 비밀번호가 맞지 않아요.",
        "trace_id": "auth-failed", "details": {}}


def test_inactive_account_cannot_login(client, auth_backend):
    change_user(auth_backend, seed.TEACHER, is_active=False)
    assert client.post(BASE + "/auth/login", json={"login_id": "teacher01", "password": "demo1234"}).status_code == 401


@pytest.mark.parametrize("login_id,role", [("parent01", "parent"), ("teacher01", "teacher"),
                                          ("director01", "director")])
def test_login_and_me_keep_contract(client, login_id, role):
    response = client.post(BASE + "/auth/login", json={"login_id": login_id, "password": "demo1234"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "user", "children", "account_token", "account", "memberships",
                         "refresh_token", "refresh_expires_at"}
    assert body["account_token"] is None and body["account"] is None
    assert body["memberships"] == [{"user_id": body["user"]["id"], "org_id": str(seed.ORG),
                                    "org_name": "가상 햇살유치원", "role": role}]
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == role
    classrooms = [{"id": str(seed.CLASS_STAR), "name": "만 4세 별빛반"}] if role == "teacher" else []
    assert body["user"]["classrooms"] == classrooms
    assert body["user"]["classroom_ids"] == [c["id"] for c in classrooms]
    assert "password" not in body["user"] and "password_hash" not in body["user"]
    claims = jwt.decode(body["access_token"], settings.jwt_secret, algorithms=["HS256"])
    assert set(claims) == {"sub", "org", "role", "ver", "iat", "exp"}
    assert claims["exp"] - claims["iat"] == settings.jwt_access_ttl_hours * 3600
    assert claims["org"] == str(seed.ORG) and claims["role"] == role and claims["ver"] == 0
    me = client.get(BASE + "/me", headers={"Authorization": "Bearer " + body["access_token"]})
    assert me.status_code == 200
    assert me.json() == {key: body[key] for key in ("user", "children", "memberships")} | {"org_phone": None}


@pytest.mark.parametrize("start,end,allowed", [(-2, -1, False), (0, 0, True), (1, 2, False)])
def test_me_rechecks_assignment_period(client, teacher, auth_backend, start, end, allowed):
    from datetime import datetime
    from app.core.schedule import KST
    today = datetime.now(KST).date()
    valid_from, valid_to = today + timedelta(days=start), today + timedelta(days=end)
    if auth_backend == "mock":
        store.state().classroom_staff[0].valid_from = valid_from
        store.state().classroom_staff[0].valid_to = valid_to
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE classroom_staff SET valid_from=:start,valid_to=:end WHERE user_id=:id"),
                               {"start": valid_from, "end": valid_to, "id": seed.TEACHER})
    login = client.post(BASE + "/auth/login", json={"login_id": "teacher01", "password": "demo1234"})
    assert login.status_code == 200
    for user in (login.json()["user"], client.get(BASE + "/me", headers=teacher).json()["user"]):
        assert user["classrooms"] == ([{"id": str(seed.CLASS_STAR), "name": "만 4세 별빛반"}] if allowed else [])
        assert user["classroom_ids"] == [c["id"] for c in user["classrooms"]]
