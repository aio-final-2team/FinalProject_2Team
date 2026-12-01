"""[TEST] 카카오와 두 원 소속·탈퇴를 같은 HTTP 장면으로 검증해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import text

from agents.photos import org_model
from app import backend
from app.core import consents, kakao, onboarding, signup
from app.core.account_auth import issue_kakao_link_token, issue_phone_token
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.onboarding import virtual_directory
from app.mock import seed, store
from tests.integration.api.test_signup_accounts import member
from tests.integration.api.test_signup_invites import (
    BASE, PASSWORD, PHONE, auth, change, child, error, invite, join, register, request_guardian, rows,
)

REDIRECT = "http://localhost:5173/auth/kakao/callback"


@pytest.fixture(autouse=True, params=["mock", "db"])
def lifecycle_backend(request, monkeypatch):
    if request.param == "db":
        engine = request.getfixturevalue("seeded_db")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM accounts"))
            connection.execute(text("DELETE FROM phone_verifications"))
        from app.core import users
        from app.modules.accounts import accounts, onboarding, invites
        from app.modules.consents import consents
        from app.modules.notifications import notifications
    else:
        from app.mock import accounts, onboarding, invites, consents, notifications
        users = store
    for name, value in dict(accounts=accounts, users=users, onboarding=onboarding, invites=invites,
                            consents=consents, notifications=notifications).items():
        monkeypatch.setattr(backend, name, value)
    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_provider="mock",
                                                   kakao_redirect_uris=(REDIRECT, REDIRECT + "2")))
    yield request.param
    org_model.forget(seed.ORG)


def kakao_login(client, identity="123", **values):
    start = client.get(BASE + "/auth/kakao/authorize-url", params={"redirect_uri": REDIRECT})
    assert start.status_code == 200, start.text
    return client.post(BASE + "/auth/kakao", json={"code": f"mock:{identity}:[가상] 이름",
        "redirect_uri": REDIRECT, "state": start.json()["state"], **values})


def withdraw(client, token, **body):
    return client.request("DELETE", BASE + "/me", headers=auth(token), **({"json": body} if body else {}))


def test_signup_lifecycle_kakao_signup_login_link_unlink_and_competing_accounts(client, lifecycle_backend):
    unlinked = kakao_login(client)
    assert unlinked.status_code == 200 and unlinked.json()["linked"] is False
    signed = client.post(BASE + "/auth/signup", json={"phone_token": issue_phone_token(PHONE),
        "display_name": "[가상] 카카오 가입", "kakao_link_token": unlinked.json()["kakao_link_token"]})
    assert signed.status_code == 201, signed.text
    logged = kakao_login(client).json()
    assert logged["account"] == signed.json()["account"] and logged["access_token"] is None
    error(client.delete(BASE + "/me/kakao", headers=auth(logged["account_token"])), 409, "PASSWORD_REQUIRED")
    another = register(client, "01011113333")
    body = {"kakao_link_token": unlinked.json()["kakao_link_token"]}
    error(client.post(BASE + "/me/kakao", headers=auth(another["account_token"]), json=body), 409, "KAKAO_TAKEN")
    assert withdraw(client, logged["account_token"]).status_code == 204
    assert client.post(BASE + "/me/kakao", headers=auth(another["account_token"]), json=body).status_code == 204
    teacher = member(lifecycle_backend, another["account"]["id"])
    switched = client.post(BASE + "/auth/switch", headers=auth(another["account_token"]), json={"user_id": teacher})
    assert switched.status_code == 200, switched.text
    assert kakao_login(client).json()["user"]["id"] == teacher
    assert client.delete(BASE + "/me/kakao", headers=auth(switched.json()["access_token"])).status_code == 204
    assert kakao_login(client).json()["linked"] is False


def test_signup_lifecycle_kakao_state_redirect_tokens_and_errors(client, teacher):
    error(client.get(BASE + "/auth/kakao/authorize-url", params={"redirect_uri": "https://outside.invalid"}),
          422, "VALIDATION_FAILED")
    for values, status, code in (({"state": "bad"}, 401, "UNAUTHENTICATED"),
                                ({"redirect_uri": REDIRECT + "2"}, 401, "UNAUTHENTICATED"),
                                ({"code": "bad"}, 401, "KAKAO_AUTH_FAILED")):
        error(kakao_login(client, **values), status, code)
    body = {"kakao_link_token": issue_kakao_link_token("123", "[가상] 이름")}
    error(client.post(BASE + "/me/kakao", json=body), 401, "UNAUTHENTICATED")
    error(client.post(BASE + "/me/kakao", headers=teacher, json=body), 401, "UNAUTHENTICATED")
    person = register(client)
    claims = jwt.decode(body["kakao_link_token"], kakao.settings.jwt_secret, algorithms=["HS256"])
    claims["exp"] = 0
    for token in (person["account_token"], issue_phone_token(PHONE),
                  jwt.encode(claims, kakao.settings.jwt_secret, algorithm="HS256")):
        error(client.post(BASE + "/me/kakao", headers=auth(person["account_token"]),
                          json={"kakao_link_token": token}), 401, "UNAUTHENTICATED")


def test_signup_lifecycle_parallel_link_preserves_one_owner(client):
    people = [register(client, phone) for phone in (PHONE, "01011113333")]
    body = {"kakao_link_token": issue_kakao_link_token("123", "[가상] 이름")}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda p: client.post(BASE + "/me/kakao", headers=auth(p["account_token"]), json=body), people))
    assert sorted(r.status_code for r in responses) == [204, 409]
    winner = people[[r.status_code for r in responses].index(204)]
    assert kakao_login(client).json()["account"] == winner["account"]


def test_signup_lifecycle_two_orgs_switch_then_withdraw_every_membership(client, director, lifecycle_backend):
    person = register(client)
    sent = invite(client, director)
    teacher = join(client, person, sent["dev_code"]).json()
    owner = register(client, "01011110000")
    free = next(r for r in virtual_directory() if r["source_code"] == "virtual-07")
    opened = client.post(BASE + "/signup/director", headers=auth(owner["account_token"]), json={
        "directory_id": str(free["id"]), "business_no": free["business_no"], "opened_on": free["opened_on"],
        "representative_name": free["representative_name"]})
    assert opened.status_code == 201, opened.text
    other_director = auth(opened.json()["access_token"])
    classroom = client.post(BASE + "/classrooms", headers=other_director,
        json={"name": "[가상] 새싹반", "age_group": 4, "school_year": 2026}).json()["classroom"]
    child_id = child(client, other_director, classroom["id"])
    _, _, pending = request_guardian(client, other_director, person, child_id=child_id)
    approved = client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=other_director)
    assert approved.status_code == 200, approved.text
    memberships = backend.accounts.memberships(UUID(person["account"]["id"]))
    guardian_id = next(str(m["user_id"]) for m in memberships if m["role"] == "parent")
    parent = client.post(BASE + "/auth/switch", headers=auth(teacher["access_token"]), json={"user_id": guardian_id}).json()
    assert len(parent["memberships"]) == 2 and parent["user"]["org_id"] != teacher["user"]["org_id"]
    assert client.post(BASE + "/auth/login", json={"login_id": PHONE, "password": PASSWORD}).json()["user"]["id"] == guardian_id
    aid = UUID(person["account"]["id"])
    change(lifecycle_backend, "accounts", aid, join_failures=[signup.now()])
    error(withdraw(client, parent["access_token"]), 422, "PASSWORD_REQUIRED")
    error(withdraw(client, parent["access_token"], password="[TEST] wrong"), 401, "UNAUTHENTICATED")
    assert len(backend.accounts.memberships(aid)) == 2
    assert withdraw(client, parent["access_token"], password=PASSWORD).status_code == 204
    account = backend.accounts.get_account(aid)
    assert not account.is_active and account.deleted_at and account.token_version == 1
    assert (account.phone, account.password_hash, account.kakao_id, account.phone_verified_at) == (None,) * 4
    assert account.display_name == "탈퇴한 사용자" and account.join_failures == []
    assert backend.accounts.memberships(aid) == []
    for membership in memberships:
        user = backend.users.get_user(membership["user_id"])
        assert not user.is_active and user.token_version == 1 and backend.users.children_of(user.id) == []
    assert len([e for e in rows(lifecycle_backend, "events") if e["action"] == "member_withdrawn"]) == 2
    assert not [r for r in rows(lifecycle_backend, "join_requests") if r["account_id"] == aid]
    for token in (person["account_token"], teacher["access_token"], parent["access_token"]):
        error(withdraw(client, token), 401, "UNAUTHENTICATED")
        error(client.post(BASE + "/auth/switch", headers=auth(token), json={"user_id": guardian_id}), 401, "UNAUTHENTICATED")
    assert client.get(BASE + "/me", headers=other_director).status_code == 200
    assert register(client)["account"]["id"] != str(aid)


def test_signup_lifecycle_demo_last_director_and_simultaneous_director_withdrawal(client, director, lifecycle_backend):
    error(client.request("DELETE", BASE + "/me", headers=director), 409, "DEMO_ACCOUNT")
    error(client.delete(BASE + "/me"), 401, "UNAUTHENTICATED")
    first, second = register(client), register(client, "01011113333")
    first_id = member(lifecycle_backend, first["account"]["id"], "director")
    change(lifecycle_backend, "users", seed.DIRECTOR, is_active=False)
    error(withdraw(client, first["account_token"], password=PASSWORD), 409, "LAST_DIRECTOR")
    assert backend.accounts.get_account(UUID(first["account"]["id"])).is_active
    second_id = member(lifecycle_backend, second["account"]["id"], "director")
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda p: withdraw(client, p["account_token"], password=PASSWORD), (first, second)))
    assert sorted(r.status_code for r in responses) == [204, 409]
    assert sum(backend.users.get_user(UUID(uid)).is_active for uid in (first_id, second_id)) == 1


@pytest.mark.parametrize("remaining", ["agreed", "unagreed", "inactive", "old_version"])
def test_signup_lifecycle_last_consent_clears_only_faces(client, lifecycle_backend, remaining):
    person = register(client)
    user_id = UUID(member(lifecycle_backend, person["account"]["id"], "parent"))
    face_ids = [uuid4(), uuid4()]
    candidates = [{"child_id": str(seed.CHILD), "percent": 99}]
    if lifecycle_backend == "mock":
        state = store.state()
        state.children[seed.CHILD].guardian_ids.append(user_id)
        state.guardian_relations[(seed.CHILD, user_id)] = "mother"
        if remaining in ("unagreed", "old_version"):
            state.consents = {k: at for k, at in state.consents.items() if k[1:3] != (seed.PARENT, "child_face")}
        if remaining == "old_version":
            state.consents[(seed.ORG, seed.PARENT, "child_face", "[TEST] old")] = signup.now()
        if remaining == "inactive":
            state.users[seed.PARENT].is_active = False
        for fid, photo_id, child_id in zip(face_ids, (seed.demo_id("f02"), seed.demo_id("f03")), (seed.CHILD, None)):
            state.class_photo_faces[fid] = {"id": fid, "org_id": seed.ORG, "feed_photo_id": photo_id,
                "child_id": child_id, "embedding": b"x" * 2048, "candidates": candidates.copy(), "decision": "auto"}
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:c,:o,:u,'mother')"),
                               {"c": seed.CHILD, "o": seed.ORG, "u": user_id})
            if remaining in ("unagreed", "old_version"):
                connection.execute(text("DELETE FROM user_consents WHERE user_id=:u AND item='child_face'"), {"u": seed.PARENT})
            if remaining == "old_version":
                connection.execute(text("INSERT INTO user_consents(org_id,user_id,item,terms_version) VALUES (:o,:u,'child_face','[TEST] old')"),
                                   {"o": seed.ORG, "u": seed.PARENT})
            if remaining == "inactive":
                connection.execute(text("UPDATE users SET is_active=false WHERE id=:u"), {"u": seed.PARENT})
            for fid, photo_id, child_id in zip(face_ids, (seed.demo_id("f02"), seed.demo_id("f03")), (seed.CHILD, None)):
                connection.execute(text("""INSERT INTO class_photo_faces(id,org_id,feed_photo_id,box,det,embedding,decision,candidates,child_id)
                    VALUES (:id,:o,:p,'[0,0,1,1]',1,:embedding,'auto',CAST(:candidates AS jsonb),:child)"""),
                    {"id": fid, "o": seed.ORG, "p": photo_id, "embedding": b"x" * 2048,
                     "candidates": json.dumps(candidates), "child": child_id})
    backend.consents.agree(backend.users.get_user(user_id), consents.required_items("parent"), CONSENT_VERSION)
    def photo_metadata():
        return [{k: v for k, v in photo.items() if k != "child_ids"} for photo in rows(lifecycle_backend, "feed_photos")]
    before_photos = photo_metadata()
    org_model._cache[seed.ORG] = object()
    assert withdraw(client, person["account_token"], password=PASSWORD).status_code == 204
    gallery = [g for g in rows(lifecycle_backend, "face_gallery") if g["child_id"] == seed.CHILD]
    faces = [f for f in rows(lifecycle_backend, "class_photo_faces") if f["id"] in face_ids]
    assert bool(gallery) == (remaining == "agreed")
    assert bool(faces[0]["candidates"]) == (remaining == "agreed")
    if remaining != "agreed":
        assert seed.ORG not in org_model._cache
        assert all(f["child_id"] is None and not f["candidates"] for f in faces)
        assert next(f for f in faces if f["id"] == face_ids[0])["embedding"] is None
    assert photo_metadata() == before_photos
    assert seed.CHILD in {r["id"] for r in rows(lifecycle_backend, "children")}
    if lifecycle_backend == "mock":
        assert all(k[1] != user_id for k in store.state().guardian_relations)


def test_signup_lifecycle_pending_request_is_removed_and_invite_revoked(client, director, lifecycle_backend):
    person, sent, pending = request_guardian(client, director)
    assert withdraw(client, person["account_token"], password=PASSWORD).status_code == 204
    assert not [r for r in rows(lifecycle_backend, "join_requests") if str(r["id"]) == pending["id"]]
    assert next(r for r in rows(lifecycle_backend, "invites") if str(r["id"]) == sent["invite"]["id"])["revoked_at"]
    assert not client.get(BASE + "/join-requests", headers=director).json()["items"]


def test_signup_lifecycle_withdraw_during_verification_cannot_open_org(client, monkeypatch):
    person = register(client)
    account_id = UUID(person["account"]["id"])
    free = next(r for r in virtual_directory() if r["source_code"] == "virtual-07")
    verify = onboarding.verify_director
    def withdraw_after_check(row, body):
        verify(row, body)
        backend.accounts.withdraw(account_id, PASSWORD)
    monkeypatch.setattr(onboarding, "verify_director", withdraw_after_check)
    response = client.post(BASE + "/signup/director", headers=auth(person["account_token"]), json={
        "directory_id": str(free["id"]), "business_no": free["business_no"], "opened_on": free["opened_on"],
        "representative_name": free["representative_name"]})
    error(response, 401, "UNAUTHENTICATED")
    assert backend.accounts.memberships(account_id) == []
    assert not next(r for r in backend.onboarding.directory("", "", 20) if r["id"] == free["id"])["claimed"]
