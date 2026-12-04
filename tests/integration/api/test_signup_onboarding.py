"""원 개설부터 반·원아 준비까지 같은 HTTP 장면을 모의·DB 두 벌에서 확인해요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from uuid import UUID, uuid4

import pytest
import httpx
from sqlalchemy import text

from app import backend
from app.core import business_verifier
from app.core.account_auth import issue_phone_token
from app.core.errors import ApiError
from app.core.onboarding import virtual_directory
from app.mock import seed, store

BASE = "/api/v1"
FREE = next(r for r in virtual_directory() if r["source_code"] == "virtual-07")


@pytest.fixture(autouse=True, params=["mock", "db"])
def onboarding_backend(request, monkeypatch):
    if request.param == "db":
        engine = request.getfixturevalue("seeded_db")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM accounts"))
            connection.execute(text("DELETE FROM phone_verifications"))
            connection.execute(text("DELETE FROM org_directory WHERE source<>'virtual'"))
        from app.core import users
        from app.modules.accounts import accounts, onboarding
        from app.modules.consents import consents
        from app.modules.daily_notes import notes
    else:
        from app.mock import accounts, onboarding, consents, notes
        users = store
    for name, module in (("accounts", accounts), ("onboarding", onboarding), ("users", users),
                         ("consents", consents), ("notes", notes)):
        monkeypatch.setattr(backend, name, module)
    return request.param


def auth(token):
    return {"Authorization": "Bearer " + token}


def register(client, phone="01011112222"):
    sent = client.post(BASE + "/auth/phone/start", json={"phone": phone})
    assert sent.status_code == 202, sent.text
    verified = client.post(BASE + "/auth/phone/verify", json={"phone": phone, "code": sent.json()["dev_code"]})
    assert verified.status_code == 200, verified.text
    response = client.post(BASE + "/auth/signup", json={"phone_token": verified.json()["phone_token"],
        "display_name": "[가상] 새 원장", "password": "[TEST] password"})
    assert response.status_code == 201, response.text
    return auth(response.json()["account_token"])


def business(row=FREE):
    return {"directory_id": str(row["id"]), "business_no": row["business_no"],
            "opened_on": row["opened_on"], "representative_name": row["representative_name"]}


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def counts(onboarding_backend):
    if onboarding_backend == "mock":
        return len(store.state().organizations), len(store.state().users), len(store.state().events)
    from app.core.db import transaction
    with transaction() as connection:
        return tuple(connection.scalar(text(f"SELECT count(*) FROM {table}")) for table in ("organizations", "users", "events"))


def test_signup_onboarding_directory_search_auth_and_safe_fields(client, director):
    headers = register(client)
    error(client.get(BASE + "/directory/orgs"), 401, "UNAUTHENTICATED")
    rows = client.get(BASE + "/directory/orgs", headers=headers).json()["items"]
    assert len(rows) == 20
    assert sum(row["claimed"] for row in rows) == 1
    assert all(set(r) == {"id", "name", "kind", "address", "region", "claimed"} for r in rows)
    assert next(r for r in rows if r["id"] == str(FREE["id"]))["claimed"] is False
    claimed = next(r for r in virtual_directory() if r["organization_id"] == seed.ORG)
    assert next(r for r in rows if r["id"] == str(claimed["id"]))["claimed"] is True
    for params, size in (({"q": "[가상] 햇살유치원"}, 1), ({"region": "없는 지역"}, 0),
                         ({"q": "%"}, 0), ({"limit": 1}, 1)):
        response = client.get(BASE + "/directory/orgs", headers=headers, params=params)
        assert response.status_code == 200 and len(response.json()["items"]) == size
    for limit in (0, 21):
        error(client.get(BASE + "/directory/orgs", headers=headers, params={"limit": limit}), 422, "VALIDATION_FAILED")
    # 연결 안 된 시연 소속과 번호 확인 토큰은 계정 권한이 아니에요.
    error(client.get(BASE + "/directory/orgs", headers=director), 401, "UNAUTHENTICATED")
    error(client.get(BASE + "/directory/orgs", headers=auth(issue_phone_token("01011112222"))), 401, "UNAUTHENTICATED")


def test_signup_onboarding_director_opens_org_and_prepares_roster(client, onboarding_backend):
    headers = register(client)
    response = client.post(BASE + "/signup/director", headers=headers, json=business())
    assert response.status_code == 201, response.text
    opened = response.json()
    assert opened["user"]["role"] == "director" and opened["user"]["consents_complete"] is False
    assert opened["memberships"][0]["org_name"] == FREE["name"] and opened["account_token"]
    director = auth(opened["access_token"])
    rows = client.get(BASE + "/directory/orgs", headers=director).json()["items"]
    assert next(r for r in rows if r["id"] == str(FREE["id"]))["claimed"] is True
    error(client.post(BASE + "/signup/director", headers=director, json=business()), 401, "UNAUTHENTICATED")
    classroom = client.post(BASE + "/classrooms", headers=director,
        json={"name": "[가상] 새싹반", "age_group": 4, "school_year": 2026})
    assert classroom.status_code == 201, classroom.text
    classroom_id = classroom.json()["classroom"]["id"]
    child = client.post(BASE + "/children", headers=director,
        json={"classroom_id": classroom_id, "display_name": "[가상] 새아이", "birth_date": "2022-03-04"})
    assert child.status_code == 201, child.text
    assert child.json()["child"]["birth_date"] == "2022-03-04"
    children = client.get(BASE + f"/classrooms/{classroom_id}/children", headers=director)
    assert children.status_code == 200 and children.json()["items"][0]["birth_date"] == "2022-03-04"
    logged_in = client.post(BASE + "/auth/login", json={"login_id": "01011112222", "password": "[TEST] password"})
    assert logged_in.status_code == 200 and logged_in.json()["user"]["id"] == opened["user"]["id"]
    if onboarding_backend == "mock":
        org = store.state().organizations[UUID(opened["user"]["org_id"])]
        events = [e.action for e in store.state().events if str(e.org_id) == opened["user"]["org_id"]]
        assert store.get_user(UUID(opened["user"]["id"])).title == "원장"
    else:
        from app.core.db import transaction
        with transaction() as connection:
            org = connection.execute(text("SELECT * FROM organizations WHERE id=:id"),
                                     {"id": UUID(opened["user"]["org_id"])}).mappings().one()
            events = list(connection.scalars(text("SELECT action FROM events WHERE org_id=:id ORDER BY id"),
                                             {"id": org["id"]}))
            assert connection.scalar(text("SELECT title FROM users WHERE id=:id"),
                                     {"id": UUID(opened["user"]["id"])}) == "원장"
    assert org["is_virtual"] and org["business_no"] == FREE["business_no"]
    assert org["verified_at"] is not None and org["verified_method"] == "mock" and org["kind"] == FREE["kind"]
    assert events == ["director_verified", "classroom_created", "child_registered"]


@pytest.mark.parametrize("failure", ["unknown", "claimed", "wrong", "unavailable"])
def test_signup_onboarding_failed_open_creates_nothing(client, onboarding_backend, monkeypatch, failure):
    headers, body = register(client), business()
    expected = (422, "BUSINESS_NOT_VERIFIED")
    if failure == "unknown":
        body["directory_id"] = str(uuid4())
        expected = (404, "NOT_FOUND")
    elif failure == "claimed":
        body = business(virtual_directory()[0])
        expected = (409, "ORG_ALREADY_CLAIMED")
    elif failure == "wrong":
        body["representative_name"] = "[가상] 다른 대표"
    else:
        def unavailable(**kwargs):
            raise ApiError(503, "VERIFIER_UNAVAILABLE")
        monkeypatch.setattr(business_verifier, "verify", unavailable)
        expected = (503, "VERIFIER_UNAVAILABLE")
    before = counts(onboarding_backend)
    error(client.post(BASE + "/signup/director", headers=headers, json=body), *expected)
    assert counts(onboarding_backend) == before


def test_signup_onboarding_concurrent_claim_is_once(client, onboarding_backend):
    headers = [register(client, phone) for phone in ("01011112222", "01011112223")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda h: client.post(BASE + "/signup/director", headers=h, json=business()), headers))
    assert sorted(r.status_code for r in results) == [201, 409]
    assert next(r for r in results if r.status_code == 409).json()["error"]["code"] == "ORG_ALREADY_CLAIMED"


def test_signup_onboarding_classroom_names_and_permissions(client, director, teacher, parent):
    body = {"name": "[가상] 새 반", "age_group": 3, "school_year": 2026}
    for headers in (teacher, parent):
        error(client.post(BASE + "/classrooms", headers=headers, json=body), 403, "FORBIDDEN_ROLE")
    assert client.post(BASE + "/classrooms", headers=director, json=body).status_code == 201
    error(client.post(BASE + "/classrooms", headers=director, json=body), 409, "CLASSROOM_EXISTS")
    assert client.post(BASE + "/classrooms", headers=director, json={**body, "school_year": 2027}).status_code == 201
    for bad in ({"name": "  "}, {"age_group": 2}, {"school_year": 100000}):
        error(client.post(BASE + "/classrooms", headers=director, json={**body, **bad}), 422, "VALIDATION_FAILED")


def test_signup_onboarding_staff_assignment_changes_scope_now(client, director, teacher, parent, onboarding_backend):
    url = BASE + f"/classrooms/{seed.CLASS_SUN}/staff/{seed.TEACHER}"
    body = {"classroom_id": str(seed.CLASS_SUN), "display_name": "[가상] 아이", "birth_date": "2021-01-01"}
    for headers in (teacher, parent):
        error(client.put(url, headers=headers, json={"is_homeroom": True}), 403, "FORBIDDEN_ROLE")
        error(client.delete(url, headers=headers), 403, "FORBIDDEN_ROLE")
    error(client.post(BASE + "/children", headers=teacher, json=body), 404, "NOT_FOUND")
    assigned = client.put(url, headers=director, json={"is_homeroom": False})
    assert assigned.status_code == 200 and assigned.json()["staff"]["is_homeroom"] is False
    assert str(seed.CLASS_SUN) in client.get(BASE + "/me", headers=teacher).json()["user"]["classroom_ids"]
    error(client.post(BASE + "/children", headers=teacher, json=body), 404, "NOT_FOUND")
    assert client.put(url, headers=director, json={"is_homeroom": True}).status_code == 200
    assert client.post(BASE + "/children", headers=teacher, json=body).status_code == 201
    assert client.delete(url, headers=director).status_code == 204
    assert str(seed.CLASS_SUN) not in client.get(BASE + "/me", headers=teacher).json()["user"]["classroom_ids"]
    error(client.get(BASE + f"/classrooms/{seed.CLASS_SUN}/children", headers=teacher), 404, "NOT_FOUND")
    assert client.delete(url, headers=director).status_code == 204
    for teacher_id in (seed.PARENT, seed.DIRECTOR, seed.NEIGHBORHOOD_PARENT, uuid4()):
        error(client.put(BASE + f"/classrooms/{seed.CLASS_SUN}/staff/{teacher_id}", headers=director,
                         json={"is_homeroom": True}), 404, "NOT_FOUND")
    error(client.put(BASE + f"/classrooms/{seed.NEIGHBORHOOD_CLASS}/staff/{seed.TEACHER}", headers=director,
                     json={"is_homeroom": True}), 404, "NOT_FOUND")
    if onboarding_backend == "mock":
        store.get_user(seed.TEACHER_OTHER).is_active = False
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": seed.TEACHER_OTHER})
    error(client.put(BASE + f"/classrooms/{seed.CLASS_SUN}/staff/{seed.TEACHER_OTHER}", headers=director,
                     json={"is_homeroom": True}), 404, "NOT_FOUND")


def test_signup_onboarding_children_homeroom_patch_and_director_move(client, director, teacher, teacher_other, parent):
    body = {"classroom_id": str(seed.CLASS_STAR), "display_name": "[가상] 아이", "birth_date": "2022-05-06"}
    error(client.post(BASE + "/children", headers=parent, json=body), 403, "FORBIDDEN_ROLE")
    error(client.post(BASE + "/children", headers=teacher_other, json=body), 404, "NOT_FOUND")
    created = client.post(BASE + "/children", headers=teacher, json=body)
    assert created.status_code == 201, created.text
    url = BASE + "/children/" + created.json()["child"]["id"]
    updated = client.patch(url, headers=teacher, json={"display_name": " [가상] 새 이름 ", "birth_date": "2022-05-07"})
    assert updated.status_code == 200 and updated.json()["child"]["display_name"] == "[가상] 새 이름"
    error(client.patch(url, headers=teacher_other, json={"display_name": "[가상] 남의 반"}), 404, "NOT_FOUND")
    error(client.patch(url, headers=teacher, json={"classroom_id": str(seed.CLASS_SUN)}), 403, "FORBIDDEN_ROLE")
    error(client.patch(url, headers=director, json={"classroom_id": str(seed.NEIGHBORHOOD_CLASS)}), 404, "NOT_FOUND")
    moved = client.patch(url, headers=director, json={"classroom_id": str(seed.CLASS_SUN)})
    assert moved.status_code == 200 and moved.json()["child"]["classroom_id"] == str(seed.CLASS_SUN)
    error(client.patch(url, headers=teacher, json={"display_name": "[가상] 옛 반"}), 404, "NOT_FOUND")
    assert client.patch(url, headers=teacher_other, json={"birth_date": "2021-01-01"}).status_code == 200
    error(client.patch(BASE + f"/children/{seed.NEIGHBORHOOD_CHILD}", headers=director,
                       json={"display_name": "[가상] 다른 원"}), 404, "NOT_FOUND")
    error(client.patch(BASE + f"/children/{uuid4()}", headers=director, json={"display_name": "[가상] 없음"}), 404, "NOT_FOUND")


@pytest.mark.parametrize("body", [{}, {"display_name": None}, {"display_name": " "}, {"birth_date": None},
                                 {"birth_date": "2999-01-01"}, {"classroom_id": None}, {"unknown": True}])
def test_signup_onboarding_rejects_invalid_child_patch(client, teacher, body):
    error(client.patch(BASE + f"/children/{seed.CHILD}", headers=teacher, json=body), 422, "VALIDATION_FAILED")


def test_signup_onboarding_seed_birth_dates_are_visible_and_not_overwritten(client, onboarding_backend, teacher, parent):
    rows = client.get(BASE + f"/classrooms/{seed.CLASS_STAR}/children", headers=teacher).json()["items"]
    assert all(date.fromisoformat(r["birth_date"]) for r in rows)
    me = client.get(BASE + "/me", headers=parent).json()
    assert me["children"][0]["birth_date"] == seed.CHILDREN[0]["birth_date"].isoformat()
    response = client.patch(BASE + f"/children/{seed.CHILD}", headers=teacher, json={"birth_date": "2022-12-25"})
    assert response.status_code == 200, response.text
    if onboarding_backend == "db":
        from app.core.db import transaction
        from db.seeds.org_directory import seed_birth_dates, seed_org_directory
        with transaction() as connection:
            seed_birth_dates(connection)
            seed_org_directory(connection)
            assert connection.scalar(text("SELECT birth_date FROM children WHERE id=:id"), {"id": seed.CHILD}) == date(2022, 12, 25)
    assert next(r for r in client.get(BASE + f"/classrooms/{seed.CLASS_STAR}/children", headers=teacher).json()["items"]
                if r["id"] == str(seed.CHILD))["birth_date"] == "2022-12-25"


def test_signup_onboarding_public_org_uses_fake_nts_and_is_not_virtual(client, onboarding_backend, monkeypatch):
    headers, row = register(client), {**FREE, "id": uuid4(), "source": "kindergarten", "source_code": "[TEST] public",
                                    "name": "[가상] 공립원", "kind": "public_kindergarten", "organization_id": None}
    if onboarding_backend == "mock":
        store.state().org_directory[row["id"]] = row
    else:
        from app.core.db import transaction
        from tools.load_org_directory import save_directory
        with transaction() as connection:
            save_directory(connection, [row])
    settings = replace(business_verifier.settings, business_verifier="nts", nts_api_key="[TEST] fake")
    monkeypatch.setattr(business_verifier, "settings", settings)
    monkeypatch.setattr(backend.onboarding, "settings", settings)
    calls = []

    def fake_post(url, *, params, timeout, json):
        assert url == business_verifier.NTS_URL and params == {"serviceKey": "[TEST] fake"} and timeout == 10
        assert json["businesses"] == [{"b_no": row["business_no"], "start_dt": "20260101",
                                      "p_nm": row["representative_name"], "b_nm": row["name"]}]
        calls.append(url)
        return httpx.Response(200, json={"data": [{"valid": "01", "status": {"b_stt_cd": "01"}}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(business_verifier.httpx, "post", fake_post)
    response = client.post(BASE + "/signup/director", headers=headers, json=business(row))
    assert response.status_code == 201, response.text
    assert len(calls) == 1
    org_id = UUID(response.json()["user"]["org_id"])
    if onboarding_backend == "mock":
        org = store.state().organizations[org_id]
    else:
        with transaction() as connection:
            org = connection.execute(text("SELECT * FROM organizations WHERE id=:id"), {"id": org_id}).mappings().one()
    assert org["is_virtual"] is False and org["verified_method"] == "nts" and org["kind"] == "public_kindergarten"
