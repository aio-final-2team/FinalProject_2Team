"""[제안] 원 일정의 같은 계약을 mock·임시 PG에서 확인해요."""

import json
from dataclasses import asdict
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api.helpers import BASE, err

PERIOD = {"from": "2026-12-01", "to": "2027-01-31"}


@pytest.fixture(autouse=True, params=["mock", "db"])
def calendar_backend(request, monkeypatch, _reset_store):
    if request.param == "db":
        request.getfixturevalue("seeded_db")
        from app.core import users
        from app.modules.documents import calendar, documents
    else:
        from app.mock import calendar, documents
        users = store
    monkeypatch.setattr(backend, "documents", documents)
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "calendar", calendar)
    return request.param


def add(mode, content="- 행사: 2026-12-18", targets=(), location="2쪽 3항", **changes):
    doc = store.Document(**({"id": uuid4(), "org_id": seed.ORG, "title": "[TEST] 가상 일정", "doc_type": "schedule",
                            "visibility": "all", "content_sha256": str(uuid4()), "effective_from": date(2026, 11, 1),
                            "created_at": store.now()} | changes))
    if mode == "mock":
        state = store.state()
        state.documents[doc.id], state.document_classrooms[doc.id] = doc, list(targets)
        index = state.next_int()
        state.chunks[index] = store.Chunk(index, doc.org_id, doc.id, 0, location, content)
    else:
        values = asdict(doc)
        with transaction() as connection:
            if doc.org_id != seed.ORG:
                connection.execute(text("INSERT INTO organizations(id,name) VALUES (:org,'[TEST] 외부')"), {"org": doc.org_id})
            connection.execute(text("INSERT INTO documents (" + ",".join(values) + ") VALUES (" +
                                    ",".join(":" + k for k in values) + ")"), values)
            for target in targets:
                connection.execute(text("INSERT INTO document_classrooms(org_id,document_id,classroom_id) VALUES (:org,:doc,:class)"),
                                   {"org": doc.org_id, "doc": doc.id, "class": target})
            connection.execute(text("INSERT INTO document_chunks(org_id,document_id,chunk_index,location,content) VALUES (:org,:doc,0,:loc,:content)"),
                               {"org": doc.org_id, "doc": doc.id, "loc": location, "content": content})
    return str(doc.id)


CANDIDATE = {"confirmed": False, "event_id": None, "closed": False}


def confirm(client, headers, document_id, title="행사", day="2026-12-18", **extra):
    response = client.post(BASE + "/calendar/events", headers=headers,
                           json={"document_id": document_id, "title": title, "date": day, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_calendar_period_overlap_preserves_conflicting_sources_and_locations(client, teacher, calendar_backend):
    first = add(calendar_backend, "- 겨울방학: 2026-12-24 ~ 2027-01-03\n- 비용: 100원\n- 잘못: 2026-13-40", doc_type="notice")
    second = add(calendar_backend, "- 겨울방학: 2026-12-26 ~ 2027-01-03")
    rows = client.get(BASE + "/calendar", headers=teacher, params={"from": "2026-12-28", "to": "2026-12-28"}).json()["items"]
    source = {"document_title": "[TEST] 가상 일정", "location": "2쪽 3항"}
    assert rows == [{"date": day, "end_date": "2027-01-03", "title": "겨울방학", "document_id": did, **source,
                     "sources": [{"document_id": did, **source}], "conflict": True,
                     "conflict_dates": ["2026-12-24", "2026-12-26"], **CANDIDATE}
                    for day, did in (("2026-12-24", first), ("2026-12-26", second))]
    for day, count in (("2026-12-24", 1), ("2027-01-03", 2), ("2027-01-04", 0)):
        assert len(client.get(BASE + "/calendar", headers=teacher, params={"from": day, "to": day}).json()["items"]) == count
    for title, location in (("[TEST] 나 자료", "가 위치"), ("[TEST] 가 자료", "나 위치"), ("[TEST] 가 자료", "가 위치")):
        add(calendar_backend, "- 나 행사: 2026-12-18\n- 가 행사: 2026-12-18", title=title, location=location)
    rows = client.get(BASE + "/calendar", headers=teacher, params={"from": "2026-12-18", "to": "2026-12-18"}).json()["items"]
    order = [("[TEST] 가 자료", "가 위치"), ("[TEST] 가 자료", "나 위치"), ("[TEST] 나 자료", "가 위치")]
    assert [(r["title"], r["document_title"], r["location"], [(x["document_title"], x["location"]) for x in r["sources"]])
            for r in rows] == [(event, *order[0], order) for event in ("가 행사", "나 행사")]


def test_calendar_merges_same_event_and_flags_date_conflicts(client, teacher, calendar_backend):
    monthly = add(calendar_backend, "- 크리스마스 행사: 2026-12-23\n- 겨울방학: 2026-12-24 ~ 2027-01-03",
                  title="[TEST] 12월 월간 일정")
    term = add(calendar_backend, "- 크리스마스  행사: 2026-12-23\n- 겨울방학: 2026-12-26 ~ 2027-01-03\n"
               "- 크리스마스 행사: 2026-12-23", title="[TEST] 2학기 학사 일정표")
    notice = add(calendar_backend, "- 크리스마스행사: 2026-12-23", title="[TEST] 크리스마스 행사 안내", doc_type="notice")
    rows = client.get(BASE + "/calendar", headers=teacher, params={"from": "2026-12-23", "to": "2026-12-31"}).json()["items"]
    src = {did: {"document_id": did, "document_title": title, "location": "2쪽 3항"} for did, title in (
        (monthly, "[TEST] 12월 월간 일정"), (term, "[TEST] 2학기 학사 일정표"), (notice, "[TEST] 크리스마스 행사 안내"))}
    assert rows == [
        {"date": "2026-12-23", "end_date": None, "title": "크리스마스 행사", **src[monthly],
         "sources": [src[monthly], src[term], src[notice]], "conflict": False, "conflict_dates": [], **CANDIDATE},
        *({"date": day, "end_date": "2027-01-03", "title": "겨울방학", **src[did], "sources": [src[did]], "conflict": True,
           "conflict_dates": ["2026-12-24", "2026-12-26"], **CANDIDATE} for day, did in (("2026-12-24", monthly), ("2026-12-26", term)))]
    window = client.get(BASE + "/calendar", headers=teacher, params={"from": "2026-12-24", "to": "2026-12-25"}).json()["items"]
    assert [(r["date"], r["conflict"], r["conflict_dates"]) for r in window] == [("2026-12-24", False, [])]


def test_calendar_repeated_events_are_not_conflicts(client, teacher, calendar_backend):
    # 한 자료에 매주 적힌 행사, 다른 달 자료에 같은 이름으로 2주보다 떨어져 적힌 행사는 충돌이 아니에요.
    add(calendar_backend, "- 숲 체험: 2026-12-03\n- 숲 체험: 2026-12-10\n- 소방 대피 훈련: 2026-12-04", title="[TEST] 12월 월간 일정")
    add(calendar_backend, "- 소방 대피 훈련: 2027-01-08", title="[TEST] 1월 월간 일정")
    rows = client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["items"]
    assert [(r["date"], r["title"]) for r in rows] == [
        ("2026-12-03", "숲 체험"), ("2026-12-04", "소방 대피 훈련"), ("2026-12-10", "숲 체험"), ("2027-01-08", "소방 대피 훈련")]
    assert not any(r["conflict"] or r["conflict_dates"] for r in rows)


def test_calendar_flags_other_document_near_a_repeated_event(client, teacher, calendar_backend):
    # 한 자료가 매주 적은 행사라도, 다른 자료가 그중 한 번을 다른 날로 적었으면 그 짝만 충돌이에요(#404 영민님 리뷰).
    add(calendar_backend, "- 숲 체험: 2026-12-03\n- 숲 체험: 2026-12-10", title="[TEST] 12월 숲 체험 안내")
    add(calendar_backend, "- 숲 체험: 2026-12-11", title="[TEST] 12월 학사 일정")
    rows = client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["items"]
    assert [(r["date"], r["conflict"], r["conflict_dates"]) for r in rows if r["title"] == "숲 체험"] == [
        ("2026-12-03", False, []),
        ("2026-12-10", True, ["2026-12-10", "2026-12-11"]),
        ("2026-12-11", True, ["2026-12-10", "2026-12-11"])]


def test_calendar_scope_status_visibility_and_current_assignments(client, parent, teacher, director, calendar_backend):
    own = add(calendar_backend, targets=[seed.CLASS_STAR])
    other = add(calendar_backend, targets=[seed.CLASS_SUN])
    public = add(calendar_backend, location="가 위치")
    staff = add(calendar_backend, visibility="staff")
    for changes in ({"status": "superseded"}, {"status": "conflict_pending"}, {"ingest_status": "failed"}):
        add(calendar_backend, **changes)
    for kind in ("menu", "policy", "consult_timetable"):
        add(calendar_backend, doc_type=kind)
    add(calendar_backend, org_id=uuid4())
    # 학부모는 확인한 일정만 봐요. 같은 날·같은 이름 후보는 확인한 일정 한 줄로 합쳐져요.
    for did in (own, other, public, staff):
        confirm(client, director, did)
    for actor, expected in ((parent, {own, public}), (teacher, {own, public, staff}), (director, {own, other, public, staff})):
        response = client.get(BASE + "/calendar", headers={**actor, "X-Request-ID": "[TEST]-calendar"}, params=PERIOD)
        assert response.status_code == 200, response.text
        rows = response.json()["items"]
        assert {x["document_id"] for r in rows for x in r["sources"]} == expected and all(r["end_date"] is None for r in rows)
        assert rows == sorted(rows, key=lambda r: (r["date"], r["title"], r["document_title"], r["location"]))
        assert client.get(BASE + "/calendar", headers=actor, params=PERIOD).json() == response.json()
    if calendar_backend == "mock":
        events = [e.__dict__ for e in store.state().events if e.action == "permission_denied"]
        store.state().classroom_staff.clear()
        store.state().children[seed.CHILD].guardian_ids.clear()
    else:
        with transaction() as connection:
            events = connection.execute(text("SELECT * FROM events WHERE action='permission_denied'")).mappings().all()
            connection.execute(text("UPDATE classroom_staff SET valid_to=CURRENT_DATE-1"))
            connection.execute(text("DELETE FROM child_guardians WHERE user_id=:user"), {"user": seed.PARENT})
    assert events == []
    for actor, expected in ((parent, {public}), (teacher, {public, staff})):
        rows = client.get(BASE + "/calendar", headers=actor, params=PERIOD).json()["items"]
        assert {x["document_id"] for r in rows for x in r["sources"]} == expected
    if calendar_backend == "mock":
        assert not any(e.action == "permission_denied" for e in store.state().events)
    else:
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM events WHERE action='permission_denied'")) == 0


def test_calendar_required_dates_validation_and_login(client, parent):
    for query in ({}, {"from": "2026-12-01"}, {"to": "2026-12-31"},
                  {"from": "bad", "to": "2026-12-31"}, {"from": "2026-02-30", "to": "2026-12-31"},
                  {"from": "2026-12-31", "to": "2026-12-01"}):
        err(client.get(BASE + "/calendar", headers=parent, params=query), 422, "VALIDATION_FAILED")
    err(client.get(BASE + "/calendar", params=PERIOD), 401, "UNAUTHENTICATED")


def test_parent_sees_only_confirmed_events_and_can_open_source(client, parent, teacher, director, calendar_backend):
    # 통신문마다 다른 날짜가 학부모에게 그대로 가지 않아요. 선생님이 한쪽을 확인하면 그 일정만, 출처 통신문과 함께 가요.
    first = add(calendar_backend, "- 겨울방학: 2026-12-24 ~ 2027-01-03", doc_type="notice", title="[TEST] 겨울방학 안내")
    add(calendar_backend, "- 겨울방학: 2026-12-26 ~ 2027-01-03", title="[TEST] 학사 일정표")
    staff_only = add(calendar_backend, "- 교사 연수: 2026-12-22", visibility="staff")
    assert client.get(BASE + "/calendar", headers=parent, params=PERIOD).json()["items"] == []
    event = confirm(client, director, first, "겨울방학", "2026-12-24", end_date="2027-01-03", closed=True)
    assert (event["confirmed"], event["closed"], event["document_id"], event["end_date"]) == (True, True, first, "2027-01-03")
    from app.modules.documents.public_title import public_title
    public_document_title = public_title("notice", date(2026, 11, 1))
    parent_event = event | {"document_title": public_document_title,
                           "sources": [{**source, "document_title": public_document_title}
                                       for source in event["sources"]]}
    for actor, expected in ((parent, parent_event), (teacher, event)):
        rows = [r for r in client.get(BASE + "/calendar", headers=actor, params=PERIOD).json()["items"] if r["title"] == "겨울방학"]
        assert rows == [expected]  # 학부모에겐 공개 제목, 교직원에겐 원래 제목을 줘요
    opened = client.get(f"{BASE}/documents/{first}", headers=parent)
    assert opened.status_code == 200 and opened.json()["document"]["id"] == first, opened.text
    err(client.get(f"{BASE}/documents/{staff_only}", headers=parent), 404, "NOT_FOUND")
    assert client.delete(f"{BASE}/calendar/events/{event['event_id']}", headers=director).status_code == 204
    assert client.get(BASE + "/calendar", headers=parent, params=PERIOD).json()["items"] == []


def record_conflicts(mode, document_id, found):
    # 올릴 때 다른 자료와 견준 결과를 적재 기록에 남겨요(ingest의 checked 이력과 같은 모양).
    if mode == "mock":
        store.add_event(None, "checked", org_id=seed.ORG, document_id=UUID(document_id), conflicts=found)
        return
    with transaction() as connection:
        connection.execute(text("INSERT INTO events (org_id, actor_type, action, detail) "
                                "VALUES (:org, 'system', 'checked', CAST(:detail AS jsonb))"),
                           {"org": seed.ORG, "detail": json.dumps({"document_id": document_id, "conflicts": found},
                                                                  ensure_ascii=False)})


def test_parent_source_hides_conflicts_with_staff_only_documents(client, parent, teacher, calendar_backend):
    # 통신문을 올릴 때 교직원 연수 안내와 날짜가 엇갈렸어도, 학부모가 통신문을 열면 연수 안내의 제목·날짜·위치가 가지 않아요.
    staff_only = add(calendar_backend, "- 겨울방학: 2026-12-26", visibility="staff", title="[TEST] 교직원 연수 안내",
                     location="연수 1쪽")
    notice = add(calendar_backend, "- 겨울방학: 2026-12-24", doc_type="notice", title="[TEST] 겨울방학 통신문")
    found = [{"label": "겨울방학", "kind": "date", "value": "2026-12-24", "location": "2쪽 3항",
              "other_document_id": staff_only, "other_document_title": "[TEST] 교직원 연수 안내",
              "other_location": "연수 1쪽", "other_value": "2026-12-26"}]
    record_conflicts(calendar_backend, notice, found)
    # 쓰고 있는 자료의 엇갈림은 맞춰 보기 장부에서만 읽어요. 옛 이력에 남은 것은 선생님에게도 다시 보이지 않아요.
    assert client.get(f"{BASE}/documents/{notice}", headers=teacher).json()["document"]["conflicts"] == []
    opened = client.get(f"{BASE}/documents/{notice}", headers=parent)
    assert opened.status_code == 200, opened.text
    document = opened.json()["document"]
    assert (document["id"], document["conflicts"], document["error"]) == (notice, [], None)
    assert [chunk["content"] for chunk in document["chunks"]] == ["- 겨울방학: 2026-12-24"]
    for staff_value in (staff_only, "연수", "2026-12-26"):
        assert staff_value not in opened.text


def test_parent_lists_only_notices_and_menus_in_reach(client, parent, teacher, calendar_backend):
    # 학부모는 식단표와 일정 없는 통신문도 찾아 열어요. 상세와 같은 범위(사용 중·보호자용·원 전체나 아이 반)에서 통신문·식단표만 와요.
    menu = add(calendar_backend, doc_type="menu", title="[TEST] 1월 식단표")
    own_notice = add(calendar_backend, doc_type="notice", targets=[seed.CLASS_STAR], title="[TEST] 별반 통신문")
    hidden = [add(calendar_backend, doc_type="notice", targets=[seed.CLASS_SUN]),
              add(calendar_backend, doc_type="notice", visibility="staff"),
              add(calendar_backend, doc_type="menu", status="superseded"),
              add(calendar_backend, doc_type="menu", status="conflict_pending"),
              add(calendar_backend, doc_type="notice", ingest_status="failed"),
              add(calendar_backend, doc_type="schedule"), add(calendar_backend, doc_type="policy"),
              add(calendar_backend, doc_type="menu", org_id=uuid4())]
    record_conflicts(calendar_backend, menu, [{"label": "점심", "kind": "date", "value": "2026-12-24", "location": "1쪽",
                                              "other_document_id": hidden[1], "other_document_title": "[TEST] 교직원용",
                                              "other_location": "1쪽", "other_value": "2026-12-26"}])
    listed = client.get(BASE + "/documents", headers=parent, params={"size": 100})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    ids = {item["id"] for item in body["items"]}
    assert {menu, own_notice} <= ids and not ids & set(hidden) and body["total"] == len(ids)
    assert all(item["doc_type"] in ("notice", "menu") for item in body["items"])
    assert all((item["conflicts"], item["error"]) == ([], None) for item in body["items"])
    assert "[TEST] 교직원용" not in listed.text
    for document_id in (menu, own_notice):  # 목록에 나온 자료는 모두 상세로 열려요.
        assert client.get(f"{BASE}/documents/{document_id}", headers=parent).status_code == 200
    page = client.get(BASE + "/documents", headers=parent, params={"size": 1, "page": 2}).json()
    assert (len(page["items"]), page["total"]) == (1, len(ids))
    staff = {item["id"] for item in client.get(BASE + "/documents", headers=teacher, params={"size": 100}).json()["items"]}
    assert {menu, own_notice, *hidden[1:7]} <= staff  # 교직원 목록은 그대로예요.


def test_confirming_one_month_keeps_next_month_conflict_to_decide(client, teacher, calendar_backend):
    # 12월 훈련을 확인해도 1월에 날짜가 엇갈린 같은 이름 훈련은 아직 아무도 정하지 않았어요. 1월 것을 확인하면 그때 짝이 사라져요.
    december = add(calendar_backend, "- 소방 대피 훈련: 2026-12-04", title="[TEST] 12월 월간 일정")
    first = add(calendar_backend, "- 소방 대피 훈련: 2027-01-08", title="[TEST] 1월 월간 일정")
    add(calendar_backend, "- 소방 대피 훈련: 2027-01-12", title="[TEST] 1월 훈련 안내", doc_type="notice")
    january = lambda: [(r["date"], r["conflict"], r["confirmed"]) for r in client.get(
        BASE + "/calendar", headers=teacher, params={"from": "2027-01-01", "to": "2027-01-31"}).json()["items"]]
    both = [("2027-01-08", True, False), ("2027-01-12", True, False)]
    assert january() == both
    confirm(client, teacher, december, "소방 대피 훈련", "2026-12-04")
    assert january() == both
    confirm(client, teacher, first, "소방 대피 훈련", "2027-01-08")
    assert january() == [("2027-01-08", False, True)]


def test_director_event_from_prose_document_reaches_parents(client, parent, teacher, director, calendar_backend):
    # 원장님이 줄글로 올린 행사는 날짜 줄이 없어 후보로 안 뽑혀요. 원장님이 그 자료로 일정을 더하면 학부모 원 일정에 떠요.
    sled = add(calendar_backend, "1월 15일(금)에는 눈썰매장으로 체험을 가요. 방수 장갑을 챙겨 주세요.", doc_type="notice",
               title="[TEST] 눈썰매 체험 안내", source="uploaded")
    assert [r for r in client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["items"]
            if r["date"] == "2027-01-15"] == []
    confirm(client, director, sled, "눈썰매 체험", "2027-01-15")
    rows = client.get(BASE + "/calendar", headers=parent, params=PERIOD).json()["items"]
    assert [(r["date"], r["title"], r["document_id"], r["confirmed"]) for r in rows] == [("2027-01-15", "눈썰매 체험", sled, True)]


def test_closed_days_one_judgment_for_calendar_and_next_attendance(client, parent, teacher, director, calendar_backend,
                                                                   monkeypatch):
    # 주말·HOLIDAYS·확인한 쉬는 날을 한 판단(school_day)으로 정해요. 원 일정과 알림장 '다음 등원일'이 같은 답을 내요.
    from dataclasses import replace
    from app.core import config, schedule
    from app.modules.daily_notes.review import next_attendance

    monkeypatch.setattr(schedule, "settings", replace(config.settings, holidays=(date(2026, 12, 25), date(2027, 1, 1))))
    doc = add(calendar_backend, "- 겨울방학: 2026-12-28 ~ 2026-12-31", doc_type="notice")
    confirm(client, director, doc, "겨울방학", "2026-12-28", end_date="2026-12-31", closed=True)
    confirm(client, teacher, doc, "재롱잔치", "2026-12-24")  # 쉬는 날이 아닌 일정은 쉬는 날에 안 들어가요
    body = client.get(BASE + "/calendar", headers=parent, params={"from": "2026-12-24", "to": "2027-01-04"}).json()
    assert body["closed_days"] == ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30",
                                   "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"]
    if calendar_backend == "mock":
        spans = backend.calendar.closed_spans(seed.ORG)
    else:
        with transaction() as connection:
            spans = backend.calendar.closed_spans(connection, seed.ORG)
    assert next_attendance(date(2026, 12, 24), spans) == date(2027, 1, 4)


def test_confirm_event_validation_roles_and_scope(client, parent, teacher, director, calendar_backend):
    doc = add(calendar_backend)
    other_class = add(calendar_backend, targets=[seed.CLASS_SUN])
    body = {"document_id": doc, "title": "행사", "date": "2026-12-18"}
    err(client.post(BASE + "/calendar/events", headers=parent, json=body), 403, "FORBIDDEN_ROLE")
    for bad in ({"end_date": "2026-12-17"}, {"title": "  "}, {"title": "가" * 101}, {"date": "2026-02-30"},
                {"closed": True, "end_date": "2027-02-16"}, {"closed": True, "end_date": "9999-12-31"}):
        err(client.post(BASE + "/calendar/events", headers=teacher, json=body | bad), 422, "VALIDATION_FAILED")
    err(client.post(BASE + "/calendar/events", headers=teacher, json=body | {"document_id": other_class}), 404, "NOT_FOUND")
    err(client.post(BASE + "/calendar/events", headers=teacher, json=body | {"document_id": str(uuid4())}), 404, "NOT_FOUND")
    longest = client.post(BASE + "/calendar/events", headers=director, json=body | {"closed": True, "end_date": "2027-02-15"})
    assert longest.status_code == 201, longest.text  # 시작·끝 포함 60일까지는 받아요
    assert client.delete(f"{BASE}/calendar/events/{longest.json()['event_id']}", headers=director).status_code == 204
    first = confirm(client, teacher, doc)
    again = confirm(client, director, doc, closed=True)  # 같은 자료·날짜·이름은 고쳐 써요
    assert again["event_id"] == first["event_id"] and again["closed"] is True
    event = confirm(client, director, other_class)
    err(client.delete(f"{BASE}/calendar/events/{event['event_id']}", headers=teacher), 404, "NOT_FOUND")
    err(client.delete(f"{BASE}/calendar/events/{uuid4()}", headers=director), 404, "NOT_FOUND")
    err(client.delete(f"{BASE}/calendar/events/{event['event_id']}", headers=parent), 403, "FORBIDDEN_ROLE")


def test_only_director_sets_or_cancels_closed_days(client, teacher, director, calendar_backend):
    # 쉬는 날은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28). 보통 일정은 선생님도 확인해요.
    doc = add(calendar_backend, "- 겨울방학: 2026-12-24 ~ 2027-01-03\n- 재롱잔치: 2026-12-18", doc_type="notice")
    winter = {"document_id": doc, "title": "겨울방학", "date": "2026-12-24", "end_date": "2027-01-03"}
    show = {"document_id": doc, "title": "재롱잔치", "date": "2026-12-18"}
    post = lambda actor, body: client.post(BASE + "/calendar/events", headers=actor, json=body)  # noqa: E731
    denied = post(teacher, winter | {"closed": True})
    err(denied, 403, "FORBIDDEN_ROLE")
    assert denied.json()["error"]["message"] == "쉬는 날(휴원·방학)은 원장님만 정하거나 취소할 수 있어요."
    ordinary = confirm(client, teacher, doc, "재롱잔치", "2026-12-18")
    assert ordinary["closed"] is False
    err(post(teacher, show | {"closed": True}), 403, "FORBIDDEN_ROLE")  # 보통 일정을 쉬는 날로 바꾸기도 막아요
    closed = confirm(client, director, doc, "겨울방학", "2026-12-24", end_date="2027-01-03", closed=True)
    err(post(teacher, winter | {"closed": False}), 403, "FORBIDDEN_ROLE")  # 쉬는 날을 보통 일정으로 바꾸기도 막아요
    err(client.delete(f"{BASE}/calendar/events/{closed['event_id']}", headers=teacher), 403, "FORBIDDEN_ROLE")
    assert "2026-12-24" in client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["closed_days"]
    assert client.delete(f"{BASE}/calendar/events/{ordinary['event_id']}", headers=teacher).status_code == 204
    assert client.delete(f"{BASE}/calendar/events/{closed['event_id']}", headers=director).status_code == 204
    assert "2026-12-24" not in client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["closed_days"]


def test_consult_slots_and_busy_seed_skip_closed_days(client, director, calendar_backend):
    # 상담 후보와 바쁜 시간 시드도 같은 쉬는 날 판단을 써요. 확인한 쉬는 날에는 후보도 수업 칸도 없어요.
    from datetime import datetime, time
    from app.core.schedule import KST

    blocks = {b["period"]["start"].date() for b in seed.demo_busy_blocks(date(2026, 12, 21))}
    assert sorted(blocks) == [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)]  # 12/24~1/3 방학, 1/4는 14일 밖
    if calendar_backend == "mock":
        return
    from app.modules.consultations.slots import find_consult_slots

    doc = add(calendar_backend, "- 재량 휴업: 2027-01-07", doc_type="notice")
    confirm(client, director, doc, "재량 휴업", "2027-01-07", closed=True)
    now = datetime.combine(date(2027, 1, 5), time(9), KST)
    with transaction() as connection:
        found = {day: find_consult_slots(connection, seed.TEACHER, day, org_id=seed.ORG, now=now)
                 for day in (date(2027, 1, 6), date(2027, 1, 7))}
    assert found[date(2027, 1, 6)] and found[date(2027, 1, 7)] == []


def test_deploy_seed_fills_confirmed_events_for_parents(client, parent, calendar_backend):
    # 배포 때 도는 db.seeds.documents가 가상 원 자료의 확인된 일정을 채워, 머지 뒤 학부모 원 일정이 비지 않아요.
    if calendar_backend == "mock":
        return
    from db.seeds.documents import seed_documents

    for _ in range(2):  # 다시 돌려도 늘지 않아요
        with transaction() as connection:
            seed_documents(connection)
    rows = client.get(BASE + "/calendar", headers=parent, params={"from": "2026-12-01", "to": "2027-02-28"}).json()
    assert [(r["date"], r["title"], r["closed"]) for r in rows["items"]] == [
        (str(day), title, closed) for _, title, day, _, closed in seed.DEMO_EVENTS]
    assert "2026-12-25" in rows["closed_days"] and "2027-01-04" not in rows["closed_days"]


def test_closed_day_only_from_whole_org_document(client, teacher, director, calendar_backend):
    # 쉬는 날은 원 전체가 쉬는 날이에요. 반 자료로 정하면 다른 반 상담 후보·다음 등원일까지 빠지니 원 전체 자료로만 받아요.
    room = add(calendar_backend, targets=[seed.CLASS_STAR])
    body = {"document_id": room, "title": "행사", "date": "2026-12-18", "closed": True}
    for actor in (teacher, director):
        response = client.post(BASE + "/calendar/events", headers=actor, json=body)
        err(response, 422, "VALIDATION_FAILED")
        assert response.json()["error"]["message"] == "쉬는 날은 원 전체 자료로만 정할 수 있어요."
    assert confirm(client, teacher, room)["closed"] is False  # 쉬는 날이 아닌 반 일정은 그대로 돼요
    assert client.get(BASE + "/calendar", headers=teacher, params=PERIOD).json()["closed_days"][:1] == ["2026-12-05"]


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_replacing_document_moves_only_events_still_in_new_version(client, parent, teacher, director, calendar_backend,
                                                                   monkeypatch, design):
    # 자료를 새 판으로 바꾸면 같은 날짜·이름 줄이 있는 확인한 일정만 새 판으로 옮겨요. 바뀐 일정은 다시 확인할 후보가 돼요.
    from dataclasses import replace
    from app.core import config

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))

    def upload(content, **data):
        response = client.post(BASE + "/documents", headers=director, data={
            "doc_type": "notice", "visibility": "all", "effective_from": "2032-12-01", **data},
            files={"file": ("[TEST] 겨울 안내.txt", content.encode())})
        assert response.status_code == 202, response.text
        return response.json()["document"]["id"]

    def calendar(actor):
        return client.get(BASE + "/calendar", headers=actor, params={"from": "2032-12-13", "to": "2032-12-31"}).json()

    rows = "- 개원 기념 휴원: 2032-12-14\n- 숲소풍: {}\n- 겨울방학: 2032-12-27 ~ {}"
    old = upload(rows.format("2032-12-17", "2032-12-29"))
    kept = confirm(client, director, old, "개원 기념 휴원", "2032-12-14", closed=True)
    confirm(client, teacher, old, "숲소풍", "2032-12-17")
    confirm(client, director, old, "겨울방학", "2032-12-27", end_date="2032-12-29", closed=True)
    new = upload(rows.format("2032-12-20", "2032-12-30"), replaces_document_id=old)
    seen = calendar(parent)
    assert [(r["event_id"], r["title"], r["document_id"]) for r in seen["items"]] == [(kept["event_id"], "개원 기념 휴원", new)]
    assert seen["closed_days"] == ["2032-12-14", "2032-12-18", "2032-12-19", "2032-12-25", "2032-12-26"]
    assert client.get(f"{BASE}/documents/{new}", headers=parent).status_code == 200
    assert [(r["title"], r["date"], r["end_date"], r["confirmed"]) for r in calendar(teacher)["items"]] == [
        ("개원 기념 휴원", "2032-12-14", None, True), ("숲소풍", "2032-12-20", None, False),
        ("겨울방학", "2032-12-27", "2032-12-30", False)]
    err(client.post(BASE + "/calendar/events", headers=teacher, json={
        "document_id": old, "title": "숲소풍", "date": "2032-12-17"}), 422, "VALIDATION_FAILED")
    # 반 자료로 바뀌면 원 전체가 쉬는 날은 옮기지 않아요.
    upload(rows.format("2032-12-21", "2032-12-30"), replaces_document_id=new, classroom_ids=str(seed.CLASS_STAR))
    assert calendar(parent)["items"] == [] and "2032-12-14" not in calendar(parent)["closed_days"]
