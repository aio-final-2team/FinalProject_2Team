"""자료 공통 제목(display_title): 올릴 때 하나 적으면 교직원·학부모가 같은 제목을 봐요. mock·DB 공유."""

import unicodedata

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import documents, seed, store
from tests.integration.api.helpers import BASE, err

DAY = "2026-12-28"


@pytest.fixture(autouse=True, params=["mock", "db"])
def title_backend(request, monkeypatch):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.documents import documents as db_documents
        modules = users, db_documents
    else:
        modules = store, documents
    for name, module in zip(("users", "documents"), modules, strict=True):
        monkeypatch.setattr(backend, name, module)
    return request.param


def upload(client, actor, filename, body, room=seed.CLASS_STAR, status=202, **extra):
    response = client.post(BASE + "/documents", headers=actor, data={
        "doc_type": "notice", "visibility": "all", "effective_from": DAY,
        **({"classroom_ids[]": str(room)} if room else {}), **extra},
        files={"file": (filename, body.encode(), "text/plain")})
    assert response.status_code == status, response.text
    return response.json().get("document")


def seen(client, actor, document_id):
    """목록과 상세의 (공통 제목, 기존 제목). 두 곳이 같아야 해요."""
    items = client.get(BASE + "/documents", headers=actor, params={"size": 100}).json()["items"]
    listed = next(d for d in items if d["id"] == document_id)
    detail = client.get(f"{BASE}/documents/{document_id}", headers=actor).json()["document"]
    pair = listed["display_title"], listed["title"]
    assert pair == (detail["display_title"], detail["title"])
    return pair


def test_same_day_notices_are_told_apart_by_one_shared_title(client, teacher, director, parent):
    show = upload(client, teacher, "[TEST] a1.txt", "[TEST] 재롱잔치를 해요", display_title="  재롱잔치 안내 ")
    winter = upload(client, teacher, "[TEST] 겨울방학 안내.v2.txt", "[TEST] 겨울방학이에요")
    assert (show["display_title"], show["title"]) == ("재롱잔치 안내", "[TEST] a1.txt")
    for actor in (teacher, director):
        assert seen(client, actor, show["id"]) == ("재롱잔치 안내", "[TEST] a1.txt")
        assert seen(client, actor, winter["id"]) == ("[TEST] 겨울방학 안내.v2", "[TEST] 겨울방학 안내.v2.txt")
    # 학부모의 기존 title은 목록·상세 모두 종류·날짜 그대로이고 파일 이름은 오지 않아요.
    assert seen(client, parent, show["id"]) == ("재롱잔치 안내", "가정통신문 · 12/28")
    assert seen(client, parent, winter["id"]) == ("[TEST] 겨울방학 안내.v2", "가정통신문 · 12/28")


def test_parent_list_title_is_never_the_file_name(client, teacher, parent):
    doc = upload(client, teacher, "[TEST] 1228_공지_최종.txt", "[TEST] 안내", display_title="재롱잔치 안내")
    listed = client.get(BASE + "/documents", headers=parent, params={"size": 100})
    assert doc["id"] in listed.text and "1228_공지_최종" not in listed.text
    # 공통 제목이 없는 예전 자료도 파일 이름 대신 종류·날짜예요.
    old = next(d for d in listed.json()["items"] if d["id"] == str(seed.MENU))
    assert old["display_title"] is None and old["title"].startswith("식단표 · ") and "가상 식단표" not in listed.text


def test_blank_title_uses_file_name_in_readable_length(client, teacher):
    mac_name = unicodedata.normalize("NFD", "가나다" * 30) + ".txt"
    assert upload(client, teacher, mac_name, "[TEST] 긴 이름", display_title="  ")["display_title"] == ("가나다" * 30)[:60]
    upload(client, teacher, "[TEST] 긴 제목.txt", "[TEST] 긴 제목", status=422, display_title="가" * 61)


def test_documents_from_before_stay_untitled(client, teacher, parent):
    assert seen(client, teacher, str(seed.MENU)) == (None, "가상 식단표")
    title, shown = seen(client, parent, str(seed.MENU))
    assert title is None and shown.startswith("식단표 · ")


def test_rename_follows_audience_permission_and_keeps_file_name(
        client, teacher, teacher_other, director, parent, title_backend):
    doc = upload(client, teacher, "[TEST] 원본.txt", "[TEST] 고칠 자료", display_title="고치기 전")
    path = f"{BASE}/documents/{doc['id']}"
    for body in ({"display_title": "  "}, {"display_title": "가" * 61}, {}):
        err(client.patch(path, headers=teacher, json=body), 422, "VALIDATION_FAILED")
    err(client.patch(path, headers=parent, json={"display_title": "학부모"}), 403, "FORBIDDEN_ROLE")
    err(client.patch(path, headers=teacher_other, json={"display_title": "다른 반"}), 404, "NOT_FOUND")
    assert seen(client, parent, doc["id"])[0] == "고치기 전"
    changed = client.patch(path, headers=teacher, json={"display_title": " 고친 제목 "})
    assert changed.status_code == 200, changed.text
    # 식단·일정 읽기와 자료 맞춰 보기는 올린 뒤에 끝나서 그 상태만 달라질 수 있어요. 제목을 고쳐도 빠지지는 않아요.
    after = changed.json()["document"]
    later = ("menu_review", "event_review", "comparison")
    assert [after[key] is None for key in later] == [title_backend == "mock"] * 3
    assert {**after, **{key: doc[key] for key in later}} == {**doc, "display_title": "고친 제목"}
    assert seen(client, parent, doc["id"]) == ("고친 제목", "가정통신문 · 12/28")

    # 원 전체 자료는 원장만 고쳐요. 예전 자료도 여기서 제목이 생겨요.
    whole = f"{BASE}/documents/{seed.MENU}"
    err(client.patch(whole, headers=teacher, json={"display_title": "담임"}), 403, "FORBIDDEN_ROLE")
    assert client.patch(whole, headers=director, json={"display_title": "12월 식단표"}).status_code == 200
    assert seen(client, parent, str(seed.MENU))[0] == "12월 식단표"
    if title_backend == "db":
        with transaction() as connection:
            assert connection.scalar(text("SELECT title FROM documents WHERE id=:id"), {"id": seed.MENU}) == "가상 식단표"


# [TEST] 자료 내리기: 두 저장소에서 같은 권한·목록·멱등성 계약이에요.
def test_withdraw_class_material_once_with_actor(client, teacher, teacher_other, director, parent, title_backend):
    doc = upload(client, teacher, '[TEST] 내릴 자료.txt', '[TEST] 내릴 자료 원문')
    path = f"{BASE}/documents/{doc['id']}"
    preview = client.get(path, headers=teacher).json()['document']['withdraw']
    assert preview == dict(allowed=True, events=0, closed_days=0, menu_days=0)
    assert client.get(path, headers=parent).json()['document']['withdraw'] is None
    err(client.delete(path, headers=teacher_other), 404, 'NOT_FOUND')
    err(client.delete(path, headers=parent), 403, 'FORBIDDEN_ROLE')
    for _ in range(2):
        assert client.delete(path, headers=teacher).status_code == 204
    for actor in (teacher, director, parent):
        assert doc['id'] not in {d['id'] for d in client.get(BASE+'/documents', headers=actor).json()['items']}
    err(client.get(path, headers=parent), 404, 'NOT_FOUND')
    assert client.get(path, headers=teacher).json()['document']['status'] == 'superseded'
    if title_backend == 'mock':
        rows = [e.__dict__ for e in store.state().events if e.detail.get('operation') == 'document_withdrawn']
    else:
        with transaction() as c:
            rows = list(c.execute(text("SELECT * FROM events WHERE detail->>'operation'='document_withdrawn'")).mappings())
    assert len(rows) == 1 and rows[0]['actor_id'] == seed.TEACHER and rows[0]['created_at']


def test_withdrawn_material_can_be_uploaded_again(client, teacher, title_backend):
    first = upload(client, teacher, '[TEST] 다시 올릴 자료.txt', '[TEST] 다시 올릴 자료 원문')
    assert client.delete(f"{BASE}/documents/{first['id']}", headers=teacher).status_code == 204
    second = upload(client, teacher, '[TEST] 다시 올릴 자료.txt', '[TEST] 다시 올릴 자료 원문')
    assert second['id'] != first['id'] and second['status'] == 'active'
    listed = {d['id'] for d in client.get(BASE+'/documents', headers=teacher).json()['items']}
    assert second['id'] in listed and first['id'] not in listed
    assert client.delete(f"{BASE}/documents/{second['id']}", headers=teacher).status_code == 204


def test_withdraw_org_material_requires_director(client, teacher, director):
    doc = upload(client, director, '[TEST] 원 전체.txt', '[TEST] 원 전체 자료', room=None)
    path = f"{BASE}/documents/{doc['id']}"
    assert not client.get(path, headers=teacher).json()['document']['withdraw']['allowed']
    err(client.delete(path, headers=teacher), 403, 'FORBIDDEN_ROLE')
    assert client.delete(path, headers=director).status_code == 204


def test_withdraw_foreign_or_missing_material_is_404(client, teacher, title_backend):
    from uuid import uuid4
    from app.core.auth import issue_token
    doc = upload(client, teacher, '[TEST] 원 안.txt', '[TEST] 원 안 자료')
    uid, org = uuid4(), uuid4()
    if title_backend == 'mock':
        store.state().users[uid] = store.User(uid,org,'teacher',str(uid),'unused','[TEST] 다른 원')
    else:
        with transaction() as c:
            c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"),dict(id=org))
            c.execute(text("INSERT INTO users(id,org_id,role,login_id,display_name,password_hash) VALUES (:id,:org,'teacher',:login,'[TEST] 다른 원','unused')"),dict(id=uid,org=org,login=str(uid)))
    foreign = backend.users.get_user(uid)
    auth = {'Authorization':'Bearer '+issue_token(foreign)}
    err(client.delete(f"{BASE}/documents/{doc['id']}", headers=auth), 404, 'NOT_FOUND')
    err(client.delete(f'{BASE}/documents/{uuid4()}', headers=teacher), 404, 'NOT_FOUND')
