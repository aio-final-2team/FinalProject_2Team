"""원장→선생님→학부모 장면과 초대 경계를 mock·일회용 DB에서 똑같이 시험해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from app import backend
from app.core import signup, sms
from app.core.account_auth import issue_phone_token
from app.core.errors import ApiError
from app.core.onboarding import virtual_directory
from app.mock import seed, store

BASE = "/api/v1"
PASSWORD = "[TEST] password"
PHONE = "01011112222"
BIRTH = "2022-03-04"


@pytest.fixture(autouse=True, params=["mock", "db"])
def invite_backend(request, monkeypatch):
    if request.param == "db":
        engine = request.getfixturevalue("seeded_db")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM accounts"))
            connection.execute(text("DELETE FROM phone_verifications"))
        from app.core import users
        from app.modules.accounts import accounts, onboarding, invites
        from app.modules.consents import consents
        from app.modules.notifications import notifications, settings as notification_settings
    else:
        from app.mock import accounts, onboarding, invites, consents, notifications, notification_settings
        users = store
    for name, value in (("accounts", accounts), ("onboarding", onboarding), ("invites", invites), ("users", users),
                        ("consents", consents), ("notifications", notifications), ("notification_settings", notification_settings)):
        monkeypatch.setattr(backend, name, value)
    return request.param


def auth(token):
    return {"Authorization": "Bearer " + token}


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def register(client, phone=PHONE):
    sent = client.post(BASE + "/auth/phone/start", json={"phone": phone})
    assert sent.status_code == 202, sent.text
    verified = client.post(BASE + "/auth/phone/verify", json={"phone": phone, "code": sent.json()["dev_code"]})
    assert verified.status_code == 200, verified.text
    response = client.post(BASE + "/auth/signup", json={"phone_token": verified.json()["phone_token"],
        "display_name": "[가상] 가입자", "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response.json()


def invite(client, creator, phone=PHONE, **values):
    response = client.post(BASE + "/invites", headers=creator, json={"kind": "teacher", "phone": phone, **values})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("kind", ["teacher", "guardian"])
def test_invite_creation_keeps_nullable_fields_and_matches_listing(client, director, teacher, monkeypatch, kind):
    from app.api.routes import invites as route
    from app.api.schemas.invites import InviteOut

    creator = director if kind == "teacher" else teacher
    target = {"child_id": str(seed.CHILD), "relation": "mother"} if kind == "guardian" else {}
    for provider in ("mock", "disabled"):
        monkeypatch.setattr(route, "settings", replace(route.settings, sms_provider=provider))
        response = invite(client, creator, kind=kind, **target)
        row = response["invite"]
        assert {"used_at", "revoked_at"} <= row.keys()
        assert row["used_at"] is None and row["revoked_at"] is None
        assert all(key in row for key, field in InviteOut.model_fields.items() if field.is_required())
        assert (response["dev_code"] is not None) == (provider == "mock")
        listed = client.get(BASE + "/invites", headers=creator).json()["items"]
        same = next(r for r in listed if r["id"] == row["id"])
        times = ("created_at", "expires_at")  # DB는 목록과 만들기 응답의 시간대 표기가 달라 시각으로 비교
        assert {k: v for k, v in same.items() if k not in times} == {k: v for k, v in row.items() if k not in times}
        assert all(datetime.fromisoformat(same[k]) == datetime.fromisoformat(row[k]) for k in times)
        assert client.delete(BASE + f"/invites/{row['id']}", headers=creator).status_code == 204
        revoked = client.get(BASE + "/invites", headers=creator).json()["items"]
        assert next(r for r in revoked if r["id"] == row["id"])["revoked_at"] is not None


def join(client, account, code, **values):
    return client.post(BASE + "/signup/join", headers=auth(account["account_token"]), json={"code": code, **values})


def child(client, creator, classroom_id=seed.CLASS_STAR):
    response = client.post(BASE + "/children", headers=creator,
        json={"classroom_id": str(classroom_id), "display_name": "[가상] 새아이", "birth_date": BIRTH})
    assert response.status_code == 201, response.text
    return response.json()["child"]["id"]


def rows(mode, table):
    if mode == "mock":
        values = getattr(store.state(), table)
        return [dict(r) if isinstance(r, dict) else asdict(r)
                for r in (values.values() if isinstance(values, dict) else values)]
    from app.core.db import transaction
    with transaction() as connection:
        return [dict(r) for r in connection.execute(text(f"SELECT * FROM {table}")).mappings()]


def change(mode, table, row_id, **values):
    row_id = row_id if isinstance(row_id, int) else UUID(str(row_id))
    if mode == "mock":
        row = getattr(store.state(), table)[row_id]
        if isinstance(row, dict):
            row.update(values)
        else:
            for key, value in values.items():
                setattr(row, key, value)
    else:
        from app.core.db import transaction
        with transaction() as connection:
            setters = ",".join(f"{key}=:{key}" for key in values)
            connection.execute(text(f"UPDATE {table} SET {setters} WHERE id=:id"), {"id": row_id, **values})


def request_guardian(client, director, account=None, **values):
    account = account or register(client)
    child_id = values.pop("child_id", None) or child(client, director)
    sent = invite(client, director, kind="guardian", child_id=child_id, relation="mother", **values)
    response = join(client, account, sent["dev_code"], child_birth_date=BIRTH)
    assert response.status_code == 202, response.text
    return account, sent, response.json()["join_request"]


def test_signup_invites_director_teacher_parent_scene(client, invite_backend):
    director_account = register(client, "01011110000")
    free = next(r for r in virtual_directory() if r["source_code"] == "virtual-07")
    opened = client.post(BASE + "/signup/director", headers=auth(director_account["account_token"]), json={
        "directory_id": str(free["id"]), "business_no": free["business_no"], "opened_on": free["opened_on"],
        "representative_name": free["representative_name"]})
    assert opened.status_code == 201, opened.text
    director = auth(opened.json()["access_token"])
    classroom = client.post(BASE + "/classrooms", headers=director,
        json={"name": "[가상] 새싹반", "age_group": 4, "school_year": 2026})
    assert classroom.status_code == 201, classroom.text
    classroom_id = classroom.json()["classroom"]["id"]
    child_id = child(client, director, classroom_id)
    sent = invite(client, director)
    teacher_account = register(client)
    assert teacher_account["pending_invites"] == 1
    joined = join(client, teacher_account, sent["dev_code"])
    assert joined.status_code == 201, joined.text
    teacher = auth(joined.json()["access_token"])
    assert joined.json()["user"]["role"] == "teacher" and not joined.json()["user"]["consents_complete"]
    assigned = client.put(BASE + f"/classrooms/{classroom_id}/staff/{joined.json()['user']['id']}",
                          headers=director, json={"is_homeroom": True})
    assert assigned.status_code == 200, assigned.text
    guardian_phone = "01011113333"
    sent_parent = invite(client, teacher, guardian_phone, kind="guardian", child_id=child_id, relation="mother")
    guardian_account = register(client, guardian_phone)
    pending = join(client, guardian_account, sent_parent["dev_code"], child_birth_date=BIRTH)
    assert pending.status_code == 202, pending.text
    request_id = pending.json()["join_request"]["id"]
    assert backend.accounts.memberships(UUID(guardian_account["account"]["id"])) == []
    notices = [n for n in rows(invite_backend, "notifications") if n["kind"] == "join_requested"]
    assert len(notices) == 1 and str(notices[0]["recipient_id"]) == joined.json()["user"]["id"]
    assert notices[0]["body"] == "[가상] 새아이 보호자 연결 요청이 왔어요."
    assert [r["id"] for r in client.get(BASE + "/join-requests", headers=teacher).json()["items"]] == [request_id]
    approved = client.post(BASE + f"/join-requests/{request_id}/approve", headers=teacher)
    assert approved.status_code == 200, approved.text
    assert approved.json()["join_request"]["status"] == "approved"
    logged = client.post(BASE + "/auth/login", json={"login_id": guardian_phone, "password": PASSWORD})
    assert logged.status_code == 200 and logged.json()["user"]["role"] == "parent"
    me = client.get(BASE + "/me", headers=auth(logged.json()["access_token"])).json()
    assert [c["id"] for c in me["children"]] == [child_id]
    member_id = UUID(me["user"]["id"])
    relation = (store.state().guardian_relations[(UUID(child_id), member_id)] if invite_backend == "mock" else
                next(r["relation"] for r in rows(invite_backend, "child_guardians") if r["user_id"] == member_id))
    assert relation == "mother"
    assert client.get(BASE + "/join-requests", headers=teacher).json()["items"] == []
    error(join(client, guardian_account, sent_parent["dev_code"], child_birth_date=BIRTH), 422, "INVITE_INVALID")
    actions = [e["action"] for e in rows(invite_backend, "events") if str(e["org_id"]) == me["user"]["org_id"]]
    assert actions.count("invite_used") == 2 and actions.count("join_requested") == actions.count("join_approved") == 1
    # 근무 시간 밖에 돌면 알림 미룸 기록(사유 코드 OUTSIDE_WORK_HOURS)이 생기므로 초대 코드·전화번호 검사에서 뺀다.
    assert not any("code" in e["detail"] or "phone" in e["detail"]
                   for e in rows(invite_backend, "events") if e["action"] != "notification_deferred")


def test_signup_invites_hash_renewal_listing_and_revoke(client, director, teacher, invite_backend, monkeypatch):
    messages = []
    monkeypatch.setattr(sms, "send", lambda phone, message: messages.append((phone, message)))
    first = invite(client, director, "010-1111-2222")
    second = invite(client, director)
    assert first["dev_code"] != second["dev_code"]
    saved = next(r for r in rows(invite_backend, "invites") if str(r["id"]) == second["invite"]["id"])
    assert saved["code_hash"] != second["dev_code"] and signup.verify_code(second["dev_code"], saved["code_hash"], purpose="invite")
    assert saved["expires_at"] - saved["created_at"] == timedelta(days=7)
    assert messages[-1] == (PHONE, f"유치온 초대 코드는 {second['dev_code']}예요. 7일 안에 가입해 주세요.")
    listed = client.get(BASE + "/invites", headers=director).json()["items"]
    assert len(listed) == 2 and next(r for r in listed if r["id"] == first["invite"]["id"])["revoked_at"]
    assert all("code_hash" not in r and "dev_code" not in r and "used_by_account" not in r for r in listed)
    assert client.get(BASE + "/invites", headers=teacher).json()["items"] == []
    error(client.delete(BASE + f"/invites/{second['invite']['id']}", headers=teacher), 404, "NOT_FOUND")
    account = register(client)
    error(join(client, account, first["dev_code"]), 422, "INVITE_INVALID")
    for _ in range(2):
        assert client.delete(BASE + f"/invites/{second['invite']['id']}", headers=director).status_code == 204
    error(join(client, account, second["dev_code"]), 422, "INVITE_INVALID")


@pytest.mark.parametrize("values", [{"kind": "guardian"}, {"kind": "teacher", "child_id": str(seed.CHILD)},
    {"phone": "01112345678"}, {"kind": "guardian", "child_id": str(seed.CHILD), "relation": "unknown"}])
def test_signup_invites_invalid_input(client, director, values):
    response = client.post(BASE + "/invites", headers=director, json={"kind": "teacher", "phone": PHONE, **values})
    error(response, 422, "VALIDATION_FAILED")


def test_signup_invites_permissions_and_homeroom_only(client, director, teacher, teacher_other, parent, invite_backend):
    error(client.post(BASE + "/invites", headers=teacher, json={"kind": "teacher", "phone": PHONE}), 403, "FORBIDDEN_ROLE")
    for path in ("/invites", "/join-requests"):
        error(client.get(BASE + path, headers=parent), 403, "FORBIDDEN_ROLE")
        error(client.get(BASE + path), 401, "UNAUTHENTICATED")
    child_id = child(client, director)
    body = {"kind": "guardian", "phone": PHONE, "child_id": child_id, "relation": "father"}
    error(client.post(BASE + "/invites", headers=teacher_other, json=body), 404, "NOT_FOUND")
    substitute_id = seed.TEACHER_OTHER
    assert client.put(BASE + f"/classrooms/{seed.CLASS_STAR}/staff/{substitute_id}", headers=director,
                      json={"is_homeroom": False}).status_code == 200
    error(client.post(BASE + "/invites", headers=teacher_other, json=body), 404, "NOT_FOUND")
    account, sent, pending = request_guardian(client, teacher, child_id=child_id)
    assert client.get(BASE + "/invites", headers=teacher).json()["items"][0]["id"] == sent["invite"]["id"]
    assert client.get(BASE + "/join-requests", headers=teacher_other).json()["items"] == []
    error(client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=teacher_other), 404, "NOT_FOUND")
    # 원래 담임도 배정이 끝나면 결정할 수 없어요. 원장은 원 전체를 봐요.
    assert client.delete(BASE + f"/classrooms/{seed.CLASS_STAR}/staff/{seed.TEACHER}", headers=director).status_code == 204
    error(client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=teacher), 404, "NOT_FOUND")
    assert client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=director).status_code == 200


@pytest.mark.parametrize("failure", ["wrong_phone", "expired", "revoked", "unknown", "birth", "missing_birth", "unknown_birth"])
def test_signup_invites_join_failures(client, director, invite_backend, failure):
    child_id = child(client, director)
    sent = invite(client, director, kind="guardian", child_id=child_id, relation="grandparent")
    account = register(client, "01099998888" if failure == "wrong_phone" else PHONE)
    code, values, expected = sent["dev_code"], {"child_birth_date": BIRTH}, (422, "INVITE_INVALID")
    if failure == "wrong_phone":
        expected = (403, "INVITE_PHONE_MISMATCH")
    elif failure == "expired":
        change(invite_backend, "invites", sent["invite"]["id"], expires_at=signup.now() - timedelta(seconds=1))
    elif failure == "revoked":
        client.delete(BASE + f"/invites/{sent['invite']['id']}", headers=director)
    elif failure == "unknown":
        code = "22222222" if code != "22222222" else "33333333"
    else:
        expected = (422, "BIRTH_DATE_MISMATCH")
        if failure == "birth":
            values["child_birth_date"] = "2022-03-05"
        elif failure == "missing_birth":
            values = {}
        else:
            change(invite_backend, "children", child_id, birth_date=None)
    error(join(client, account, code, **values), *expected)
    assert rows(invite_backend, "join_requests") == []
    assert backend.accounts.memberships(UUID(account["account"]["id"])) == []


def test_signup_invites_rate_limit_persists_and_expires(client, director, invite_backend, monkeypatch):
    account = register(client)
    for index in range(10):
        error(join(client, account, "22222222"), 429 if index == 9 else 422,
              "RATE_LIMITED" if index == 9 else "INVITE_INVALID")
    saved = backend.accounts.get_account(UUID(account["account"]["id"]))
    assert len(saved.join_failures) == 10
    sent = invite(client, director)
    error(join(client, account, sent["dev_code"]), 429, "RATE_LIMITED")
    at = signup.now()
    monkeypatch.setattr(signup, "now", lambda: at + timedelta(hours=1, seconds=1))
    assert join(client, account, sent["dev_code"]).status_code == 201
    assert backend.accounts.get_account(saved.id).join_failures == []


@pytest.mark.parametrize("approve", [True, False])
def test_signup_invites_duplicate_request_and_decision(client, director, invite_backend, approve):
    account, sent, pending = request_guardian(client, director)
    error(join(client, account, sent["dev_code"], child_birth_date=BIRTH), 409, "JOIN_ALREADY_REQUESTED")
    action = "approve" if approve else "reject"
    response = client.post(BASE + f"/join-requests/{pending['id']}/{action}", headers=director)
    assert response.status_code == 200, response.text
    assert response.json()["join_request"]["decided_by"] == str(seed.DIRECTOR)
    assert response.json()["join_request"]["decided_at"]
    for again in ("approve", "reject"):
        error(client.post(BASE + f"/join-requests/{pending['id']}/{again}", headers=director), 409, "JOIN_ALREADY_DECIDED")
    assert len(backend.accounts.memberships(UUID(account["account"]["id"]))) == int(approve)
    assert len([e for e in rows(invite_backend, "events") if e["action"] == "join_" + ("approved" if approve else "rejected")]) == 1
    # 승인하면 그 보호자에게만 "아이와 연결됐어요" 한 줄, 거절은 원의 사용자가 없어 알림이 없어요.
    members = {m.user_id if hasattr(m, "user_id") else m["user_id"]
               for m in backend.accounts.memberships(UUID(account["account"]["id"]))}
    approved = [n for n in rows(invite_backend, "notifications") if n["kind"] == "join_approved"]
    assert [str(n["recipient_id"]) for n in approved] == [str(m) for m in members]
    if not approve:
        error(join(client, account, sent["dev_code"], child_birth_date=BIRTH), 409, "JOIN_ALREADY_REQUESTED")
        sent_again = invite(client, director, kind="guardian", child_id=pending["child_id"], relation="mother")
        assert join(client, account, sent_again["dev_code"], child_birth_date=BIRTH).status_code == 202


@pytest.mark.parametrize("invalid", ["revoked", "expired"])
def test_signup_invites_pending_cannot_approve_invalid_invite(client, director, invite_backend, invalid):
    account, sent, pending = request_guardian(client, director)
    if invalid == "revoked":
        client.delete(BASE + f"/invites/{sent['invite']['id']}", headers=director)
    else:
        change(invite_backend, "invites", sent["invite"]["id"], expires_at=signup.now() - timedelta(seconds=1))
    error(client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=director), 409, "INVITE_INVALID")
    assert client.post(BASE + f"/join-requests/{pending['id']}/reject", headers=director).status_code == 200
    assert not backend.accounts.memberships(UUID(account["account"]["id"]))


def test_signup_invites_no_homeroom_notifies_director(client, director, invite_backend):
    classroom = client.post(BASE + "/classrooms", headers=director,
        json={"name": "[가상] 담임 없는 반", "age_group": 4, "school_year": 2026}).json()["classroom"]
    child_id = child(client, director, classroom["id"])
    request_guardian(client, director, child_id=child_id)
    notices = [n for n in rows(invite_backend, "notifications") if n["kind"] == "join_requested"]
    assert len(notices) == 1 and notices[0]["recipient_id"] == seed.DIRECTOR


def test_signup_invites_concurrent_teacher_join_and_guardian_decision(client, director, invite_backend):
    sent, account = invite(client, director), register(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: join(client, account, sent["dev_code"]), range(2)))
    assert sorted(r.status_code for r in results) == [201, 422]
    assert len(backend.accounts.memberships(UUID(account["account"]["id"]))) == 1
    _, sent, pending = request_guardian(client, director, account=account)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda action: client.post(BASE + f"/join-requests/{pending['id']}/{action}", headers=director),
                                ("approve", "reject")))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len([e for e in rows(invite_backend, "events") if e["action"] in ("join_approved", "join_rejected")]) == 1


def test_signup_invites_account_token_required_and_used_cannot_revoke(client, director):
    account, sent = register(client), invite(client, director)
    error(client.post(BASE + "/signup/join", json={"code": sent["dev_code"]}), 401, "UNAUTHENTICATED")
    error(client.post(BASE + "/signup/join", headers=auth(issue_phone_token(PHONE)), json={"code": sent["dev_code"]}),
          401, "UNAUTHENTICATED")
    joined = join(client, account, sent["dev_code"])
    assert joined.status_code == 201
    error(client.post(BASE + "/signup/join", headers=auth(joined.json()["access_token"]), json={"code": sent["dev_code"]}),
          401, "UNAUTHENTICATED")
    error(client.delete(BASE + f"/invites/{sent['invite']['id']}", headers=director), 409, "INVITE_USED")


def test_signup_invites_sms_failure_rolls_back_replacement(client, director, invite_backend, monkeypatch):
    sent, account = invite(client, director), register(client)
    def fail(*args):
        raise ApiError(503, "SMS_UNAVAILABLE")
    monkeypatch.setattr(sms, "send", fail)
    error(client.post(BASE + "/invites", headers=director, json={"kind": "teacher", "phone": PHONE}), 503, "SMS_UNAVAILABLE")
    assert len(rows(invite_backend, "invites")) == 1
    assert rows(invite_backend, "invites")[0]["revoked_at"] is None
    assert join(client, account, sent["dev_code"]).status_code == 201


def test_signup_invites_cross_org_objects_are_hidden(client, director):
    _, sent, pending = request_guardian(client, director)
    account = register(client, "01011114444")
    free = next(r for r in virtual_directory() if r["source_code"] == "virtual-07")
    opened = client.post(BASE + "/signup/director", headers=auth(account["account_token"]), json={
        "directory_id": str(free["id"]), "business_no": free["business_no"], "opened_on": free["opened_on"],
        "representative_name": free["representative_name"]})
    assert opened.status_code == 201, opened.text
    other = auth(opened.json()["access_token"])
    assert client.get(BASE + "/invites", headers=other).json()["items"] == []
    assert client.get(BASE + "/join-requests", headers=other).json()["items"] == []
    error(client.delete(BASE + f"/invites/{sent['invite']['id']}", headers=other), 404, "NOT_FOUND")
    for action in ("approve", "reject"):
        error(client.post(BASE + f"/join-requests/{pending['id']}/{action}", headers=other), 404, "NOT_FOUND")
    error(client.post(BASE + "/invites", headers=other, json={"kind": "guardian", "phone": PHONE,
          "child_id": str(seed.CHILD), "relation": "mother"}), 404, "NOT_FOUND")


def test_signup_invites_guardian_race_and_siblings_reuse_membership(client, director, invite_backend):
    account = register(client)
    first_child = child(client, director)
    sent = invite(client, director, kind="guardian", child_id=first_child, relation="father")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: join(client, account, sent["dev_code"], child_birth_date=BIRTH), range(2)))
    assert sorted(r.status_code for r in results) == [202, 409]
    pending = next(r.json()["join_request"] for r in results if r.status_code == 202)
    assert client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=director).status_code == 200
    first_member = backend.accounts.memberships(UUID(account["account"]["id"]))[0]
    _, _, second = request_guardian(client, director, account=account)
    assert client.post(BASE + f"/join-requests/{second['id']}/approve", headers=director).status_code == 200
    assert backend.accounts.memberships(UUID(account["account"]["id"])) == [first_member]
    assert {str(c.id) for c in backend.users.children_of(first_member["user_id"])} == {first_child, second["child_id"]}
    assert len([n for n in rows(invite_backend, "notifications") if n["kind"] == "join_requested"]) == 2


def test_signup_invites_concurrent_failures_cannot_bypass_limit(client, invite_backend):
    account = register(client)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: join(client, account, "22222222"), range(12)))
    assert [r.status_code for r in results].count(422) == 9
    assert [r.status_code for r in results].count(429) == 3
    assert len(backend.accounts.get_account(UUID(account["account"]["id"])).join_failures) == 10


def test_signup_invites_notification_http_read_and_scope(client, director, teacher, teacher_other, invite_backend):
    request_guardian(client, teacher)
    notice = next(n for n in rows(invite_backend, "notifications") if n["kind"] == "join_requested")
    assert notice["title"] == "보호자 연결 요청이 왔어요" and notice["recipient_id"] == seed.TEACHER
    assert notice["deliver_after"] >= notice["created_at"] and notice["status"] == "pending"
    # 근무 시간 계약은 그대로 두고, 이미 노출 시각이 된 알림을 실제 HTTP로 읽어요.
    change(invite_backend, "notifications", notice["id"], deliver_after=signup.now() - timedelta(seconds=1))
    response = client.get(BASE + "/notifications", headers=teacher)
    assert response.status_code == 200, response.text
    actual = next(n for n in response.json()["items"] if n["id"] == notice["id"])
    assert actual["kind"] == "join_requested" and actual["read_at"] is None
    assert not any(n["id"] == notice["id"] for n in client.get(BASE + "/notifications", headers=teacher_other).json()["items"])
    path = BASE + f"/notifications/{notice['id']}/read"
    error(client.post(path, headers=teacher_other), 404, "NOT_FOUND")
    read = client.post(path, headers=teacher)
    assert read.status_code == 200 and read.json()["notification"]["read_at"]
    assert client.post(path, headers=teacher).json()["notification"]["read_at"] == read.json()["notification"]["read_at"]


def test_withdrawn_child_cannot_be_joined_again(client, director, invite_backend, seeded_db):
    """퇴소 전에 온 연결 요청과 초대로 보호자가 다시 붙지 않아요."""
    if invite_backend != "db":
        pytest.skip("퇴소 처리는 DB에만 있어요")
    from app.maintenance import withdraw_child
    account, sent, pending = request_guardian(client, director)
    child_id = pending["child_id"]
    left = invite(client, director, "01033334444", kind="guardian", child_id=child_id, relation="father")
    todo = withdraw_child.withdraw(UUID(child_id))
    assert (todo["join_request_ids"], len(todo["invite_ids"])) == ([UUID(pending["id"])], 2)
    withdraw_child.withdraw(UUID(child_id), apply=True)

    assert client.get(BASE + "/join-requests", headers=director).json()["items"] == []
    assert all(r["revoked_at"] for r in client.get(BASE + "/invites", headers=director).json()["items"] if r["child_id"] == child_id)
    assert client.post(BASE + f"/join-requests/{pending['id']}/approve", headers=director).status_code in (404, 409)
    error(client.post(BASE + "/invites", headers=director, json={"kind": "guardian", "phone": "01055556666", "child_id": child_id,
                                                               "relation": "mother"}), 404, "NOT_FOUND")
    # 퇴소와 같은 때에 만든 초대가 남아도 코드가 통하지 않아요.
    change(invite_backend, "invites", left["invite"]["id"], revoked_at=None)
    late = register(client, "01033334444")
    error(join(client, late, left["dev_code"], child_birth_date=BIRTH), 422, "INVITE_INVALID")
    assert not [r for r in rows(invite_backend, "child_guardians") if str(r["child_id"]) == child_id]
    # 다시 돌리면 그 초대까지 닫혀요.
    withdraw_child.withdraw(UUID(child_id), apply=True)
    assert not withdraw_child.pending(withdraw_child.withdraw(UUID(child_id)))
