"""[TEST] 아이별 지난 관찰 기록 조회(days·child_id·previous_date)와 권한 경계를 모의·임시 PG에서 확인해요."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err

URL_STAR = BASE + f"/classrooms/{seed.CLASS_STAR}/records"
URL_SUN = BASE + f"/classrooms/{seed.CLASS_SUN}/records"


@pytest.fixture(autouse=True, params=["mock", "db"])
def daily_records_backend(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.daily_records import records as daily_records
    else:
        from app.mock import daily_records
        users = store
    for name, module in dict(users=users, daily_records=daily_records).items():
        monkeypatch.setattr(backend, name, module)
    return request.param


def create(client, headers, url=URL_STAR, **changes):
    response = client.post(url, headers=headers,
                           json={"child_id": str(seed.CHILD), "body": "[TEST] 관찰 기록", **changes})
    assert response.status_code == 201, response.text
    return response.json()


def aide_headers(client):
    res = client.post(BASE + "/auth/login", json={"login_id": "teacher03", "password": seed.DEMO_PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def denied_count(mode):
    if mode == "db":
        with transaction() as connection:
            return connection.scalar(text("SELECT count(*) FROM events WHERE action='permission_denied'"))
    return sum(1 for e in store.state().events if e.action == "permission_denied")


def test_history_window_child_filter_order_and_previous_date(client, teacher):
    today = store.now().date()
    yday = today - timedelta(days=1)
    d6 = today - timedelta(days=6)
    d45 = today - timedelta(days=45)
    d80 = today - timedelta(days=80)

    create(client, teacher, body="[TEST] 오늘 1", note_date=today.isoformat())
    create(client, teacher, body="[TEST] 오늘 2", note_date=today.isoformat())
    y1 = create(client, teacher, body="[TEST] 어제 1", note_date=yday.isoformat())
    y2 = create(client, teacher, body="[TEST] 어제 2", note_date=yday.isoformat())
    r6 = create(client, teacher, body="[TEST] 6일 전", note_date=d6.isoformat())
    r45 = create(client, teacher, body="[TEST] 45일 전", note_date=d45.isoformat())
    r80 = create(client, teacher, body="[TEST] 80일 전", note_date=d80.isoformat())
    create(client, teacher, child_id=str(seed.demo_id("503")), body="[TEST] 다른 아이 어제", note_date=yday.isoformat())

    page1 = client.get(URL_STAR, headers=teacher,
                       params={"date": yday.isoformat(), "days": 31, "child_id": str(seed.CHILD)})
    assert page1.status_code == 200, page1.text
    data1 = page1.json()
    assert data1["items"] == [y1, y2, r6]
    assert data1["previous_date"] == d45.isoformat()

    page2 = client.get(URL_STAR, headers=teacher,
                       params={"date": data1["previous_date"], "days": 31, "child_id": str(seed.CHILD)})
    assert page2.status_code == 200, page2.text
    data2 = page2.json()
    assert data2["items"] == [r45]
    assert data2["previous_date"] == d80.isoformat()

    page3 = client.get(URL_STAR, headers=teacher,
                       params={"date": data2["previous_date"], "days": 31, "child_id": str(seed.CHILD)})
    assert page3.status_code == 200, page3.text
    data3 = page3.json()
    assert data3["items"] == [r80]
    assert data3["previous_date"] is None

    # 31일 구간이 비어 있고 45일 전에만 기록이 있는 아이도 previous_date로 바로 이어질 수 있어야 한다.
    empty_child = str(seed.demo_id("5401"))
    create(client, teacher, child_id=empty_child, body="[TEST] 오래전 단일 기록", note_date=d45.isoformat())
    gap = client.get(URL_STAR, headers=teacher,
                     params={"date": yday.isoformat(), "days": 31, "child_id": empty_child})
    assert gap.status_code == 200, gap.text
    assert gap.json()["items"] == []
    assert gap.json()["previous_date"] == d45.isoformat()


def test_history_permissions_roles_and_assistant(client, teacher, teacher_other, director, parent, daily_records_backend):
    today = store.now().date()
    yday = today - timedelta(days=1)
    star_row = create(client, teacher, body="[TEST] 별빛반 어제", note_date=yday.isoformat())
    sun_row = create(client, teacher_other, url=URL_SUN, child_id=str(seed.CHILD_OTHER),
                     body="[TEST] 햇님반 어제", note_date=yday.isoformat())
    foreign_org, foreign_class = uuid4(), uuid4()
    if daily_records_backend == "db":
        with transaction() as connection:
            connection.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"), {"id": foreign_org})
            connection.execute(text("INSERT INTO classrooms(id,org_id,name,school_year) VALUES (:id,:org,'[TEST] 반',2026)"),
                               {"id": foreign_class, "org": foreign_org})
    else:
        store.state().classrooms[foreign_class] = store.Classroom(foreign_class, foreign_org, "[TEST] 반")

    params = {"date": yday.isoformat(), "days": 31, "child_id": str(seed.CHILD)}
    # 미인증 · 보호자
    err(client.get(URL_STAR, params=params), 401, "UNAUTHENTICATED")
    err(client.get(URL_STAR, headers=parent, params=params), 403, "FORBIDDEN_ROLE")

    before_denied = denied_count(daily_records_backend)
    # 다른 반 교사
    err(client.get(URL_STAR, headers=teacher_other, params=params), 404, "NOT_FOUND")
    # 원장: 같은 기관 두 반 OK, 다른 기관 반 404
    assert client.get(URL_STAR, headers=director, params=params).json()["items"] == [star_row]
    assert client.get(URL_SUN, headers=director,
                      params={"date": yday.isoformat(), "days": 31, "child_id": str(seed.CHILD_OTHER)}).json()["items"] == [sun_row]
    err(client.get(BASE + f"/classrooms/{foreign_class}/records", headers=director, params=params), 404, "NOT_FOUND")

    # 맡은 반 없는 보조 교사
    aide = aide_headers(client)
    err(client.get(URL_STAR, headers=aide, params=params), 404, "NOT_FOUND")
    assert denied_count(daily_records_backend) == before_denied + 3

    # 별빛반에 is_homeroom=False로 활성 배정된 보조 교사는 조회 가능
    if daily_records_backend == "db":
        with transaction() as connection:
            connection.execute(text("""INSERT INTO classroom_staff(org_id,classroom_id,user_id,is_homeroom)
                VALUES (:org,:class,:user,false)"""),
                {"org": seed.ORG, "class": seed.CLASS_STAR, "user": seed.TEACHER_AIDE})
    else:
        store.state().classroom_staff.append(
            store.ClassroomStaff(seed.CLASS_STAR, seed.TEACHER_AIDE, is_homeroom=False))
    res = client.get(URL_STAR, headers=aide, params=params)
    assert res.status_code == 200, res.text
    assert res.json()["items"] == [star_row]

    # 배정 기간이 만료된 보조 교사는 다시 차단
    if daily_records_backend == "db":
        with transaction() as connection:
            connection.execute(text("""UPDATE classroom_staff SET valid_to=:day
                WHERE org_id=:org AND classroom_id=:class AND user_id=:user"""),
                {"day": yday, "org": seed.ORG, "class": seed.CLASS_STAR, "user": seed.TEACHER_AIDE})
    else:
        for s in store.state().classroom_staff:
            if s.classroom_id == seed.CLASS_STAR and s.user_id == seed.TEACHER_AIDE:
                s.valid_to = yday
    err(client.get(URL_STAR, headers=aide, params=params), 404, "NOT_FOUND")
    assert denied_count(daily_records_backend) == before_denied + 4


def test_history_transferred_child_and_deleted_records(client, teacher, teacher_other, director, daily_records_backend):
    today = store.now().date()
    yday = today - timedelta(days=1)
    d45 = today - timedelta(days=45)

    kept_old = create(client, teacher, body="[TEST] 별빛반 어제 남긴 글", note_date=yday.isoformat())
    removed_yday = create(client, teacher, body="[TEST] 어제 지운 글", note_date=yday.isoformat())
    removed_45 = create(client, teacher, body="[TEST] 45일 전 지운 글", note_date=d45.isoformat())
    assert client.delete(BASE + f"/records/{removed_yday['id']}", headers=teacher).status_code == 204
    assert client.delete(BASE + f"/records/{removed_45['id']}", headers=teacher).status_code == 204

    # 아이를 별빛반 → 햇님반으로 이동
    if daily_records_backend == "db":
        with transaction() as connection:
            connection.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child AND org_id=:org"),
                               {"room": seed.CLASS_SUN, "child": seed.CHILD, "org": seed.ORG})
    else:
        store.state().children[seed.CHILD].classroom_id = seed.CLASS_SUN

    moved_new = create(client, teacher_other, url=URL_SUN, child_id=str(seed.CHILD),
                       body="[TEST] 햇님반 새 글", note_date=today.isoformat())

    params = {"date": today.isoformat(), "days": 31, "child_id": str(seed.CHILD)}
    # 새 담임(햇님반)은 햇님반 기록만 보고, 옛 별빛반 기록과 지운 기록은 못 본다.
    sun_view = client.get(URL_SUN, headers=teacher_other, params=params).json()
    assert sun_view["items"] == [moved_new]
    assert sun_view["previous_date"] is None
    err(client.get(URL_STAR, headers=teacher_other, params=params), 404, "NOT_FOUND")

    # 옛 담임(별빛반)은 별빛반 기록만 보고, 새 햇님반 기록과 지운 기록은 못 본다.
    star_view = client.get(URL_STAR, headers=teacher, params=params).json()
    assert star_view["items"] == [kept_old]
    assert star_view["previous_date"] is None  # 45일 전 유일한 기록이 삭제되어 None

    # 원장은 각 반 경로에서 해당 반 기록만 각각 조회한다.
    assert client.get(URL_STAR, headers=director, params=params).json()["items"] == [kept_old]
    assert client.get(URL_SUN, headers=director, params=params).json()["items"] == [moved_new]


def test_history_validation_and_backwards_compatibility(client, teacher):
    today = store.now().date()
    r1 = create(client, teacher, body="[TEST] 첫째", note_date=today.isoformat())
    r2 = create(client, teacher, child_id=str(seed.demo_id("503")), body="[TEST] 둘째", note_date=today.isoformat())

    for bad in ({"days": 0}, {"days": 32}, {"child_id": "wrong"}):
        err(client.get(URL_STAR, headers=teacher, params={"date": today.isoformat(), **bad}), 422, "VALIDATION_FAILED")

    # 기존 호출(date만)은 previous_date가 None이고 기존 순서(child_id, created_at, id)를 유지한다.
    legacy = client.get(URL_STAR, headers=teacher, params={"date": today.isoformat()})
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["items"] == [r1, r2]
    assert legacy.json()["previous_date"] is None
