"""[TEST] 카카오와 두 원 소속·탈퇴를 같은 HTTP 장면으로 검증해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from copy import deepcopy
from datetime import date
import json
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import text

from agents.photos import org_model
from app import backend
from app.core import consents, kakao, media, onboarding, signup
from app.core.auth import issue_token
from app.core.account_auth import issue_kakao_link_token, issue_phone_token
from app.core.constants import CONSENT_VERSION
from app.core.db import transaction
from app.core.onboarding import virtual_directory
from app.mock import seed, store
from tests.integration.api.test_signup_accounts import member
from tests.integration.api.test_feed import post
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
        from app.modules.feed import feed, growth_videos
        from app.modules.photos import class_photos
    else:
        from app.mock import accounts, onboarding, invites, consents, notifications, feed, growth_videos, class_photos
        users = store
    for name, value in dict(accounts=accounts, users=users, onboarding=onboarding, invites=invites,
                            consents=consents, notifications=notifications, feed=feed,
                            growth_videos=growth_videos, class_photos=class_photos).items():
        monkeypatch.setattr(backend, name, value)
    monkeypatch.setattr(kakao, "settings", replace(kakao.settings, kakao_provider="mock",
                                                   kakao_redirect_uris=(REDIRECT, REDIRECT + "2")))
    yield request.param
    org_model.forget(seed.ORG)
    org_model.forget(seed.NEIGHBORHOOD_ORG)


def kakao_login(client, identity="123", **values):
    start = client.get(BASE + "/auth/kakao/authorize-url", params={"redirect_uri": REDIRECT})
    assert start.status_code == 200, start.text
    return client.post(BASE + "/auth/kakao", json={"code": f"mock:{identity}:[가상] 이름",
        "redirect_uri": REDIRECT, "state": start.json()["state"], **values})


def withdraw(client, token, **body):
    return client.request("DELETE", BASE + "/me", headers=auth(token), **({"json": body} if body else {}))


def remember(mode, org_id, owner_id):
    """[TEST] 탈퇴할 사람의 기억 한 건과 응대 규칙 한 건을 심어요."""
    if mode == "mock":
        from app.mock.records import Memory, Rule
        state = store.state()
        memory = Memory(state.next_int(), org_id, owner_id, "tone", "[TEST] 탈퇴하면 지울 말투")
        rule = Rule(uuid4(), org_id, owner_id, "slot_unavailable", "[TEST] 탈퇴하면 지울 규칙", {"after": "14:00"})
        state.memories[memory.id], state.rules[rule.id] = memory, rule
        return
    with transaction() as connection:
        key = {"org": org_id, "owner": owner_id}
        connection.execute(text("""INSERT INTO memories(org_id,owner_id,kind,content)
            VALUES (:org,:owner,'tone','[TEST] 탈퇴하면 지울 말투')"""), key)
        connection.execute(text("""INSERT INTO memory_rules(org_id,owner_id,reason_code,rule_text,rule_json)
            VALUES (:org,:owner,'slot_unavailable','[TEST] 탈퇴하면 지울 규칙','{"after":"14:00"}')"""), key)


def test_signup_lifecycle_kakao_signup_login_link_unlink_and_competing_accounts(client, lifecycle_backend):
    unlinked = kakao_login(client)
    assert unlinked.status_code == 200 and unlinked.json()["linked"] is False
    signed = client.post(BASE + "/auth/signup", json={"phone_token": issue_phone_token(PHONE),
        "display_name": "[가상] 카카오 가입", "kakao_link_token": unlinked.json()["kakao_link_token"]})
    assert signed.status_code == 201, signed.text
    logged = kakao_login(client).json()
    assert logged["refresh_token"] and logged["refresh_expires_at"]
    renewed = client.post(BASE + "/auth/refresh", json={"refresh_token": logged["refresh_token"]})
    assert renewed.status_code == 200 and renewed.json()["account"] == logged["account"]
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
    teacher_id = UUID(teacher["user"]["id"])
    remember(lifecycle_backend, UUID(teacher["user"]["org_id"]), teacher_id)
    assert withdraw(client, parent["access_token"], password=PASSWORD).status_code == 204
    # 기억해 둔 정보와 내 응대 규칙은 탈퇴와 함께 지운다. 기억은 지운 표시만 남고 내용은 비운다.
    mine = [m for m in rows(lifecycle_backend, "memories") if m["owner_id"] == teacher_id]
    assert len(mine) == 1 and mine[0]["deleted_at"] and (mine[0]["content"], mine[0]["structured"]) == ("", {})
    rule_table = "rules" if lifecycle_backend == "mock" else "memory_rules"
    assert not [r for r in rows(lifecycle_backend, rule_table) if r["owner_id"] == teacher_id]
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


def test_guardian_consent_is_confirmed_by_one_text_message(client, lifecycle_backend, monkeypatch):
    """만 14세 미만 아이의 법정대리인 동의는 확인했다고 문자로 알려요(시행령 제17조의2①1호)."""
    from app.core import sms
    from app.core.constants import CONSENT_CONFIRM_MESSAGE
    person = register(client)
    sent = []
    monkeypatch.setattr(sms, "send", lambda phone, text: sent.append((phone, text)))
    parent = backend.users.get_user(UUID(member(lifecycle_backend, person["account"]["id"], "parent")))
    backend.consents.agree(parent, consents.required_items("parent"), CONSENT_VERSION)
    assert sent == [(PHONE, CONSENT_CONFIRM_MESSAGE)]
    # 같은 동의를 다시 보내면 새로 저장한 게 없어서 다시 보내지 않아요.
    backend.consents.agree(parent, consents.required_items("parent"), CONSENT_VERSION)
    assert len(sent) == 1
    notices = [e["detail"].get("guardian_notice") for e in sorted(rows(lifecycle_backend, "events"), key=lambda e: e["id"])
               if e["action"] == "consent_agreed" and e["actor_id"] == parent.id]
    assert notices == ["sms"]
    # 번호가 없는 시연 계정과 교직원에게는 보내지 않아요.
    for uid in (seed.PARENT, seed.TEACHER):
        user = backend.users.get_user(uid)
        if lifecycle_backend == "mock":
            store.state().consents = {k: at for k, at in store.state().consents.items() if k[1] != uid}
        else:
            with transaction() as connection:
                connection.execute(text("DELETE FROM user_consents WHERE user_id=:u"), {"u": uid})
        backend.consents.agree(user, consents.required_items(user.role), CONSENT_VERSION)
    assert len(sent) == 1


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
    assert not next(r for r in backend.onboarding.directory(free["name"], "", 20) if r["id"] == free["id"])["claimed"]


@pytest.mark.parametrize("failure", [None, "feed_post_deleted", "member_withdrawn"])
def test_signup_lifecycle_withdraw_content_and_preserve_org_records(
        client, parent, parent_other, teacher, lifecycle_backend, monkeypatch, tmp_path, failure):
    mode = lifecycle_backend
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    person = register(client)
    aid = UUID(person["account"]["id"])
    members = [seed.PARENT, seed.NEIGHBORHOOD_PARENT]
    own = []
    for uid in members:
        change(mode, "users", uid, account_id=aid)
        user = backend.users.get_user(uid)
        own.append(post(client, auth(issue_token(user)), root=f"{BASE}/organizations/{user.org_id}",
                        tags=[[seed.CHILD if uid == seed.PARENT else seed.NEIGHBORHOOD_CHILD]]))
    change(mode, "feed_posts", own[1]["id"], status="hidden")
    change(mode, "users", members[1], is_active=False)
    if mode == "mock":
        store.state().children[seed.CHILD].guardian_ids.append(seed.PARENT_OTHER)
    else:
        with transaction() as connection:
            connection.execute(text("INSERT INTO child_guardians(child_id,org_id,user_id,relation) VALUES (:c,:o,:u,'father')"),
                               {"c": seed.CHILD, "o": seed.ORG, "u": seed.PARENT_OTHER})
    other = post(client, teacher, root=f"{BASE}/organizations/{seed.ORG}", tags=[[seed.CHILD]])
    asked = []
    for actor in (parent, parent_other):
        response = client.post(BASE + f"/posts/{other['id']}/comments", headers=actor, json={"body": "[TEST] 남의 글에 댓글"})
        assert response.status_code == 201
        asked.append(response.json()["comment"]["id"])
        assert client.put(BASE + f"/posts/{other['id']}/like", headers=actor).status_code == 200
    # 서로의 댓글에 답글과 좋아요를 남겨요. 탈퇴자의 댓글 가운데 남이 답글을 단 것만 자리가 남아야 해요.
    for actor, target in ((parent, asked[1]), (parent_other, asked[0])):
        assert client.post(BASE + f"/posts/{other['id']}/comments", headers=actor,
                           json={"body": "[TEST] 답글", "reply_to": target}).status_code == 201
        assert client.put(BASE + f"/comments/{target}/like", headers=actor).status_code == 200
    uploads = [(seed.feed_png(), media.inspect(seed.feed_png()), [])]
    backend.class_photos.create(backend.users.get_user(seed.TEACHER), seed.CLASS_STAR, date.today(), uploads)
    # 탈퇴자가 쓴 알림장 입력도 원의 기록이므로 남겨요.
    input_id, note_id = uuid4(), uuid4()
    if mode == "mock":
        from app.mock.records import Note, NoteInput
        state = store.state()
        state.note_inputs[input_id] = NoteInput(input_id, seed.ORG, seed.CLASS_STAR, date.today(), "[TEST] 활동", "", seed.PARENT)
        state.notes[note_id] = Note(note_id, seed.ORG, input_id, seed.CHILD, date.today(), {"day": "[TEST] 원 기록"})
    else:
        with transaction() as connection:
            connection.execute(text("""INSERT INTO daily_note_inputs(id,org_id,classroom_id,note_date,author_id,activities)
                VALUES (:id,:org,:class,:day,:user,'[TEST] 활동')"""),
                {"id": input_id, "org": seed.ORG, "class": seed.CLASS_STAR, "day": date.today(), "user": seed.PARENT})
            connection.execute(text("""INSERT INTO daily_notes(id,org_id,input_id,child_id,note_date,content)
                VALUES (:id,:org,:input,:child,:day,'{"day":"[TEST] 원 기록"}')"""),
                {"id": note_id, "org": seed.ORG, "input": input_id, "child": seed.CHILD, "day": date.today()})
    owned_photos = {UUID(p["id"]) for item in own for p in item["photos"]}
    # 같은 아이의 다른 글 얼굴과 학습 자료는 남는지도 확인해요.
    for photo_id in [*owned_photos, UUID(other["photos"][0]["id"])]:
        photo = next(p for p in rows(mode, "feed_photos") if p["id"] == photo_id)
        child_id = seed.CHILD if photo["org_id"] == seed.ORG else seed.NEIGHBORHOOD_CHILD
        face = {"id": uuid4(), "org_id": photo["org_id"], "feed_photo_id": photo_id, "photo_id": None,
                "child_id": child_id, "embedding": b"x" * 2048, "candidates": [], "decision": "auto", "box": [0, 0, 1, 1], "det": 1}
        gallery = {"id": uuid4(), "org_id": photo["org_id"], "child_id": child_id,
                   "embedding": face["embedding"], "source": "confirmed", "source_face_id": face["id"]}
        if mode == "mock":
            store.state().class_photo_faces[face["id"]] = face
            store.state().face_gallery[gallery["id"]] = gallery
            store.state().feed_photos[photo_id]["faces"] = [face]
        else:
            with transaction() as connection:
                connection.execute(text("""INSERT INTO class_photo_faces(id,org_id,feed_photo_id,child_id,embedding,candidates,decision,box,det)
                    VALUES (:id,:org_id,:feed_photo_id,:child_id,:embedding,'[]','auto','[0,0,1,1]',1)"""), face)
                connection.execute(text("""INSERT INTO face_gallery(id,org_id,child_id,embedding,source,source_face_id)
                    VALUES (:id,:org_id,:child_id,:embedding,:source,:source_face_id)"""), gallery)
    for uid in [*members, seed.PARENT_OTHER]:
        user = backend.users.get_user(uid)
        child_id = seed.CHILD if user.org_id == seed.ORG else seed.NEIGHBORHOOD_CHILD
        video = {"id": uuid4(), "org_id": user.org_id, "child_id": child_id, "requester_id": uid,
                 "status": "done", "photo_ids": [next(iter(owned_photos))] * 3, "created_at": signup.now(),
                 "storage_path": f"videos/{uuid4()}.mp4", "size_bytes": 12, "error": None}
        # 성장 영상 작업이 실제로 쓰는 videos/ 아래에 만들어요.
        media.path(video["storage_path"]).parent.mkdir(parents=True, exist_ok=True)
        media.path(video["storage_path"]).write_bytes(b"[TEST] video")
        with backend.growth_videos.session(child_id) as videos:
            videos.save(video)
    aliases = {"daily_notes": "notes", "daily_note_inputs": "note_inputs", "request_messages": "messages", "consultation_bookings": "bookings"}
    kept = ["class_photos", "daily_notes", "daily_note_inputs", "requests", "request_messages", "consultation_bookings", "consultation_notes", "memories"]
    tables = kept + ["feed_posts", "feed_photos", "class_photo_faces", "face_gallery", "feed_comments", "feed_likes", "feed_comment_likes",
                     "growth_videos", "accounts", "users", "events", "phone_verifications"]
    def snapshot():
        return deepcopy({t: sorted(rows(mode, aliases.get(t, t) if mode == "mock" else t), key=repr) for t in tables})
    before = snapshot()
    children_before = {c["id"] for c in rows(mode, "children")}
    files_before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    for org in (seed.ORG, seed.NEIGHBORHOOD_ORG):
        org_model._cache[org] = object()
    if failure:
        target, name = (store, "add_event") if mode == "mock" and failure == "member_withdrawn" else (backend.feed, "record")
        original = getattr(target, name)
        def fail(*args, **kwargs):
            if failure in args:
                raise RuntimeError("[TEST] 탈퇴 이력 저장 실패")
            return original(*args, **kwargs)
        monkeypatch.setattr(target, name, fail)
    response = withdraw(client, person["account_token"], password=PASSWORD)
    if failure:
        error(response, 500, "INTERNAL_ERROR")
        assert snapshot() == before
        assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == files_before
        assert backend.accounts.get_account(aid).is_active
        return
    assert response.status_code == 204, response.text
    after = snapshot()
    assert all(after[t] == before[t] for t in kept)
    assert {c["id"] for c in rows(mode, "children")} == children_before
    assert all(org not in org_model._cache for org in (seed.ORG, seed.NEIGHBORHOOD_ORG))
    assert not owned_photos.intersection(p["id"] for p in after["feed_photos"])
    assert not [f for f in after["class_photo_faces"] if f["feed_photo_id"] in owned_photos]
    removed_faces = {f["id"] for f in before["class_photo_faces"] if f["feed_photo_id"] in owned_photos}
    assert not [g for g in after["face_gallery"] if g["source_face_id"] in removed_faces]
    assert any(g["source_face_id"] == face["id"] for g in after["face_gallery"])
    if mode == "db":
        assert not [t for t in rows(mode, "feed_photo_children") if t["photo_id"] in owned_photos]
    seat = next(r for r in after["feed_comments"] if r["id"] == UUID(asked[0]))
    assert seat["deleted_at"] and seat["body"] == "(지운 글)"
    after["feed_comments"].remove(seat)
    for table, column in (("feed_comments", "author_id"), ("feed_likes", "user_id"), ("growth_videos", "requester_id")):
        assert after[table] == [r for r in before[table] if r[column] not in members]
    assert after["feed_comment_likes"] == []  # 탈퇴자가 누른 것도, 탈퇴자의 댓글에 달린 것도 지워요.
    talk = client.get(BASE + f"/posts/{other['id']}/comments", headers=teacher).json()["items"]
    assert [(c["body"], c["deleted"], c["author_label"] == "") for c in talk] == [
        ("지운 댓글이에요", True, True), ("[TEST] 답글", False, False), ("[TEST] 남의 글에 댓글", False, False)]
    gone = {p["storage_path"] for p in before["feed_photos"] if p["id"] in owned_photos}
    gone.update(v["storage_path"] for v in before["growth_videos"] if v["requester_id"] in members)
    assert all(not media.path(name).exists() for name in gone)
    assert all(p.read_bytes() == data for p, data in files_before.items() if p not in {media.path(n) for n in gone})
    for item, org in zip(own, (seed.ORG, seed.NEIGHBORHOOD_ORG)):
        if org == seed.ORG:
            assert item["id"] not in {p["id"] for p in client.get(BASE + f"/organizations/{org}/posts", headers=teacher).json()["items"]}
        assert next(p for p in after["feed_posts"] if str(p["id"]) == item["id"])["deleted_at"]
        assert any(e["action"] == "feed_post_deleted" and e["detail"].get("post_id") == item["id"]
                   and e["detail"].get("reason") == "withdrawn" for e in after["events"])
    assert client.get(BASE + f"/posts/{other['id']}", headers=teacher).json()["post"]["id"] == other["id"]
