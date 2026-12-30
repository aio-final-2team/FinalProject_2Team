"""[TEST] QA 원의 격리·재시드·트랜잭션과 안전한 진단 계약."""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import Depends
from sqlalchemy import text

from app import backend
from app.api.routes import qa_reset, qa_sandbox
from app.core import config, media, request_id, users
from app.core.auth import current_user
from app.core.db import transaction
from app.core.qa_orgs import QA_ORGS, qa_id
from app.main import app
from app.mock import seed, store
from app.modules.daily_notes import notes
from app.modules.requests import requests
from app.modules.consents import consents
from db.seeds import qa_orgs
from db.seeds.demo import seed_demo
from db.seeds.documents import seed_documents
from db.seeds.memories import seed_memories
from db.seeds.care_notes import seed_care_notes
from db.seeds.consultations import seed_consultations
from db.seeds.daily_records import seed_daily_records
from db.seeds.history import seed_history

BASE = "/api/v1"
SIGNUP_ROWS = {"invites": 10, "join_requests": 4, "users": 3, "child_guardians": 1, "events": 15, "notifications": 2}
RESET = BASE + "/qa/sandbox/reset"


@pytest.fixture
def qa_db(seeded_db, monkeypatch, tmp_path):
    settings = replace(config.settings, data_backend="db", qa_tools=True,
                       qa_password=secrets.token_urlsafe(20), media_dir=str(tmp_path))
    for module in (qa_sandbox, qa_reset, qa_orgs, request_id, media):
        monkeypatch.setattr(module, "settings", settings)
    from app.modules.accounts import onboarding
    for name, module in dict(users=users, notes=notes, request_actions=requests, consents=consents, onboarding=onboarding).items():
        monkeypatch.setattr(backend, name, module)
    with transaction() as connection:
        for seeder in (seed_documents, seed_memories, seed_care_notes, seed_consultations, seed_daily_records):
            seeder(connection)
        # QA 원 견본과 같은 조건(요청 날짜를 오늘 기준으로)이라야 데모 원과 행 수를 견줄 수 있어요.
        seed_history(connection, relative_requests=True)
        qa_orgs.seed_qa_orgs(connection)
    return settings


def login(client, tag="sj", role="teacher01"):
    response = client.post(BASE + "/auth/login", json={"login_id": f"{tag}.{role}" if tag else role,
        "password": qa_sandbox.settings.qa_password if tag else seed.DEMO_PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def snapshot(org):
    # access_logs는 이 시험이 보내는 읽기·초기화 요청 자신이 남기는 서비스 기록이라 견본·복원 비교에서 빼요.
    with transaction() as connection:
        return {table: sorted([dict(row) for row in connection.execute(text(f"SELECT * FROM {table} WHERE org_id=:org"),
                {"org": org}).mappings()], key=lambda row: str(sorted(row.items())))
                for table in qa_orgs.DELETE_ORDER if table != "access_logs"}


def counted(deleted):
    return {table: count for table, count in deleted.items() if table != "access_logs"}


def create(client, headers, tag="sj", trace=None):
    return client.post(BASE + "/requests", headers={**headers, **({"X-Request-ID": trace} if trace else {})},
        json={"client_request_id": str(uuid4()), "type": "inquiry", "body": "[TEST] QA 원 문의",
              "child_id": str(qa_id(tag, seed.CHILD) if tag else seed.CHILD)})


def test_qa_orgs_match_seed_and_second_boot_preserves_edits(client, qa_db):
    from app.modules.feed import feed
    from unittest.mock import patch

    with transaction() as connection:
        actual = set(connection.scalars(text("""SELECT c.table_name FROM information_schema.columns c
            JOIN information_schema.tables t USING(table_catalog,table_schema,table_name)
            WHERE c.table_schema='public' AND c.column_name='org_id' AND t.table_type='BASE TABLE'""")))
        assert set(qa_orgs.DELETE_ORDER) == actual - set(qa_orgs.KEPT_TABLES)
    demo = snapshot(seed.ORG)
    rooms = {r["video_room"] for r in demo["consultation_bookings"] if r["mode"] == "video"}
    for org in QA_ORGS[:5]:
        current = snapshot(qa_id(org["tag"], seed.ORG))
        current_rooms = {r["video_room"] for r in current["consultation_bookings"] if r["mode"] == "video"}
        assert len(current_rooms) == 1 and rooms.isdisjoint(current_rooms)
        rooms.update(current_rooms)
        # QA 원에는 가입 중간 상태(초대 10·연결 요청 4·가입 계정 소속 3)가 더 있어요.
        # 근무 시간 밖에 시드한 알림은 보류 사건(0046)을 하나씩 더 남겨요. 시각에 따라 달라지는 사건은 세지 않아요.
        stable = lambda rows: sum(r.get("action") != "notification_deferred" for r in rows)  # noqa: E731
        assert {t: stable(rows) for t, rows in current.items()} == {t: stable(rows) + SIGNUP_ROWS.get(t, 0) for t, rows in demo.items()}
        assert {u["display_name"] for u in current["users"] if u["account_id"] is None} == {u["display_name"] for u in demo["users"]}
    # 로그인은 갱신 토큰을 저장하므로 시드끼리의 행 수를 견준 뒤에 해요.
    with patch.object(backend, "feed", feed):
        for org in QA_ORGS:
            rows = client.get(BASE + "/feed/neighborhood", headers=login(client, org["tag"], "parent01")).json()
            assert rows["total"] == 2
            assert {p["author_label"] for p in rows["items"]} == {org["name"] + " 이웃원 학부모"}
    with transaction() as connection:
        connection.execute(text("UPDATE children SET display_name='[TEST] 유지' WHERE id=:id"),
                           {"id": qa_id("sj", seed.CHILD)})
    before = {qa_id(o["tag"], seed.ORG): snapshot(qa_id(o["tag"], seed.ORG)) for o in QA_ORGS}
    with transaction() as connection:
        qa_orgs.seed_qa_orgs(connection)
        assert connection.scalar(text("SELECT count(*) FROM organizations")) == 14
    assert {org: snapshot(org) for org in before} == before
    assert snapshot(seed.ORG) == demo


def test_qa_org_order_and_signup_identifiers_are_unique():
    from db.seeds.signup_states import code, phone

    assert [(o["tag"], o["name"], o["login_prefix"]) for o in QA_ORGS] == [
        (tag, f"QA {name} 원", f"{tag}.") for tag, name in
        (("sj", "성주"), ("ym", "영민"), ("jh", "지혜"), ("ih", "인혜"), ("tw", "태웅"))
    ] + [("film", "햇살유치원", "film.")]
    assert len({phone(o["tag"], slot) for o in QA_ORGS for slot in range(1, 13)}) == 72
    assert phone("film", 1) == "01000000601"
    assert len({code(o["tag"], "TCHR") for o in QA_ORGS}) == 6


@pytest.mark.parametrize("tag,name,bookings", [("film", "손영민 선생님", 0), ("sj", "별빛반 선생님", 1)])
def test_film_reset_keeps_name_and_january_seventh_afternoon_free(client, qa_db, monkeypatch, tag, name, bookings):
    from datetime import date, datetime
    from app.core.schedule import KST, school_day
    from app.modules.documents.calendar import closed_spans
    from db.seeds import consultations, daily_records, demo, history

    class FilmingDay(datetime):
        @classmethod
        def now(cls, tz=None):
            value = cls(2027, 1, 4, 10, tzinfo=KST)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    for module in (seed, demo, consultations, daily_records, history):
        monkeypatch.setattr(module, "datetime", FilmingDay)
    headers = login(client, tag)
    assert client.get(BASE + "/me", headers=headers).json()["user"]["display_name"] == name
    org, teacher = qa_id(tag, seed.ORG), qa_id(tag, seed.TEACHER)
    others = {qa_id(o["tag"], seed.ORG): snapshot(qa_id(o["tag"], seed.ORG))
              for o in QA_ORGS if o["tag"] != tag}
    others[seed.ORG] = snapshot(seed.ORG)
    with transaction() as connection:
        connection.execute(text("UPDATE users SET display_name='[TEST] 바꾼 이름' WHERE id=:id"), {"id": teacher})
    for _ in range(2):
        response = client.post(RESET, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["org_name"] == ("햇살유치원" if tag == "film" else "QA 성주 원")
        assert client.get(BASE + "/me", headers=headers).json()["user"]["display_name"] == name
        state = snapshot(org)
        if tag == "film":
            assert "별빛반 선생님" not in json.dumps(state, ensure_ascii=False, default=str)
        guardian = next(u for u in state["users"] if u["login_id"] == f"{tag}.parent-c4-12")
        child = next(c for c in state["children"] if c["display_name"] == "지아")
        assert child["classroom_id"] == qa_id(tag, seed.CLASS_STAR)
        assert any(g["child_id"] == child["id"] and g["user_id"] == guardian["id"] for g in state["child_guardians"])
        assert any(g["child_id"] == child["id"] for g in state["face_gallery"])
        assert any(s["classroom_id"] == child["classroom_id"] and s["user_id"] == teacher for s in state["classroom_staff"])
        assert all(any(d["title"].startswith(title) for d in state["documents"])
                   for title in ("1월 가정통신문", "1월 월간 일정"))
        assert len(state["daily_notes"]) == 400 and len(state["class_photos"]) == 36
        assert {n["note_date"] for n in state["daily_notes"]} == set(history.school_days(date(2027, 1, 4), 10))
        start, end = (FilmingDay(2027, 1, 7, hour, tzinfo=KST) for hour in (14, 17))
        with transaction() as connection:
            assert school_day(start.date(), closed_spans(connection, org))
            args = {"org": org, "teacher": teacher, "room": qa_id(tag, seed.ROOM), "start": start, "end": end}
            assert connection.scalar(text("""SELECT count(*) FROM consultation_bookings WHERE org_id=:org
                AND status='confirmed' AND (teacher_id=:teacher OR room_id=:room)
                AND period && tstzrange(:start,:end,'[)')"""), args) == bookings
            assert connection.scalar(text("""SELECT count(*) FROM staff_busy_blocks WHERE org_id=:org
                AND user_id=:teacher AND period && tstzrange(:start,:end,'[)')"""), args) == 0
    assert {o: snapshot(o) for o in others} == others


def test_existing_qa_org_gets_new_terms_consents_on_next_boot(client, qa_db):
    # 약관 판이 바뀐 뒤 다시 켜도 이미 있는 QA 원 계정은 동의 화면 없이 들어가야 해요.
    org = qa_id("sj", seed.ORG)
    count = "SELECT count(*) FROM user_consents WHERE org_id=:org"
    with transaction() as connection:
        before = connection.scalar(text(count), {"org": org})
        connection.execute(text("DELETE FROM user_consents WHERE org_id=:org"), {"org": org})
    for role in ("parent01", "teacher01"):
        headers = login(client, "sj", role)
        assert client.get(BASE + "/consents", headers=headers).json()["complete"] is False
    with transaction() as connection:
        qa_orgs.seed_qa_orgs(connection)
        assert connection.scalar(text(count), {"org": org}) == before
    for role in ("parent01", "teacher01"):
        assert client.get(BASE + "/consents", headers=login(client, "sj", role)).json()["complete"] is True


def test_login_sees_own_children_and_rejects_other_orgs(client, qa_db):
    headers = login(client)
    own = client.get(f"{BASE}/classrooms/{qa_id('sj', seed.CLASS_STAR)}/children", headers=headers)
    assert own.status_code == 200 and str(qa_id("sj", seed.CHILD)) in own.text
    for org, classroom, request in ((seed.ORG, seed.CLASS_STAR, seed.REQUEST_COUGH),
            (qa_id("ym", seed.ORG), qa_id("ym", seed.CLASS_STAR), qa_id("ym", seed.REQUEST_COUGH))):
        assert client.get(f"{BASE}/classrooms/{classroom}/children", headers=headers).status_code == 404
        assert client.get(f"{BASE}/requests/{request}", headers=headers).status_code == 404


def test_reset_restores_all_tables_and_keeps_other_org_rows_and_token(client, qa_db):
    headers, parent = login(client), login(client, role="parent01")
    org = qa_id("sj", seed.ORG)
    initial = snapshot(org)
    assert create(client, parent).status_code == 202
    response = client.post(BASE + "/daily-notes/drafts", headers=headers,
        json={"classroom_id": str(qa_id("sj", seed.CLASS_STAR)), "note_date": store.now().date().isoformat(),
              "activities": "[TEST] 산책", "supplies": "[TEST] 수건"})
    assert response.status_code == 202, response.text
    before = snapshot(org)
    others = {o: snapshot(o) for o in (seed.ORG, qa_id("ym", seed.ORG))}
    response = client.post(RESET, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["org_name"] == "QA 성주 원"
    assert counted(body["deleted"]) == {table: len(rows) for table, rows in before.items()}
    assert body["seeded"] == {table: len(initial[table]) for table in ("users", "children", "documents")}
    after = snapshot(org)
    assert {t: len(r) for t, r in after.items()} == {
        t: 0 if t == "refresh_tokens" else len(r) + (t == "events") for t, r in initial.items()}
    for table in initial:
        if table == "refresh_tokens":
            continue  # 되돌리면 기존 갱신 토큰은 지우고 시드로 다시 만들지 않아요.
        # 가입 중간 상태의 이력·알림은 실제 가입 길로 새로 써서 번호가 새로 매겨져요. 견본에서 복사한 행만 견줘요.
        copied = lambda rows: {r["id"] for r in rows if "id" in r and not (type(r["id"]) is int and r["id"] < 10**12)}  # noqa: E731
        assert copied(initial[table]) <= copied(after[table])
    audits = [e for e in after["events"] if e["detail"].get("tool") == "qa_sandbox_reset"]
    assert len(audits) == 1 and audits[0]["detail"]["deleted"] == body["deleted"]
    assert audits[0]["actor_id"] == qa_id("sj", seed.TEACHER)
    assert {o: snapshot(o) for o in others} == others
    assert client.get(f"{BASE}/classrooms/{qa_id('sj', seed.CLASS_STAR)}/children", headers=headers).status_code == 200
    assert client.post(RESET, headers=parent).status_code == 200


def test_qa_reset_clears_fixed_meetup_rsvps_and_missed_reads(client, qa_db, monkeypatch):
    from app.modules.feed import missed
    from app.modules.meetups import meetups

    monkeypatch.setattr(backend, "meetups", meetups)
    monkeypatch.setattr(backend, "missed", missed)
    today = store.now().date()
    saturday = today + timedelta(days=(5 - today.weekday()) % 7 + 7)  # 다음다음 주말이라 언제 돌려도 앞날이에요
    org = qa_id("sj", seed.ORG)
    initial = snapshot(org)
    for tag in ("sj", "ym"):
        parent = login(client, tag, "parent01")
        classroom = f"{BASE}/classrooms/{qa_id(tag, seed.CLASS_STAR)}"
        response = client.post(classroom + "/meetups", headers=parent, json={
            "title": "[TEST] 초기화할 확정 모임", "place": "[TEST] 가상 공원",
            "date_from": saturday.isoformat(), "date_to": (saturday + timedelta(days=1)).isoformat(),
            "duration_minutes": 60, "preference": "weekend_day"})
        assert response.status_code == 201, response.text
        meetup = response.json()
        root = f"{BASE}/class-meetups/{meetup['id']}"
        assert client.put(root + "/rsvp", headers=parent, json={"attendance": "yes"}).status_code == 200
        fixed = client.post(root + "/fix", headers=parent, json={"slot_id": meetup["slots"][0]["id"]})
        assert fixed.status_code == 200 and fixed.json()["status"] == "fixed", fixed.text
        read = client.post(classroom + "/missed/read", headers=parent)
        assert read.status_code == 200 and read.json()["read_at"], read.text
    headers = login(client)
    before = snapshot(org)
    others = {o: snapshot(o) for o in (seed.ORG, qa_id("ym", seed.ORG))}
    with monkeypatch.context() as failed:
        def fail(*args):
            raise RuntimeError("[TEST] 확정 모임 초기화 실패")
        failed.setattr(qa_orgs, "populate", fail)
        assert client.post(RESET, headers=headers).status_code == 500
        assert snapshot(org) == before
    response = client.post(RESET, headers=headers)
    assert response.status_code == 200, response.text
    assert counted(response.json()["deleted"]) == {t: len(rows) for t, rows in before.items()}
    after = snapshot(org)
    # 시드 모임만 남고, QA 중에 만든 모임·참석·읽음은 사라져요.
    for table in ("class_meetups", "class_meetup_slots", "class_meetup_rsvps", "class_missed_reads"):
        assert len(before[table]) > len(initial[table])
        assert [row.get("id") for row in after[table]] == [row.get("id") for row in initial[table]]
    assert [m["status"] for m in after["class_meetups"]].count("fixed") == 1
    assert {t: len(rows) for t, rows in after.items()} == {
        t: 0 if t == "refresh_tokens" else len(rows) + (t == "events") for t, rows in initial.items()}
    assert {o: snapshot(o) for o in others} == others
    assert client.get(f"{BASE}/classrooms/{qa_id('sj', seed.CLASS_STAR)}/children", headers=headers).status_code == 200


def test_reset_failure_rolls_back_all_deletions(client, qa_db, monkeypatch):
    headers = login(client)
    before = snapshot(qa_id("sj", seed.ORG))
    def fail(*args):
        raise RuntimeError("[TEST] seed failure")
    monkeypatch.setattr(qa_orgs, "populate", fail)
    assert client.post(RESET, headers=headers).status_code == 500
    assert snapshot(qa_id("sj", seed.ORG)) == before


def test_concurrent_resets_are_serialized(client, qa_db):
    headers = login(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(RESET, headers=headers), range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert len([e for e in snapshot(qa_id("sj", seed.ORG))["events"]
                if e["detail"].get("tool") == "qa_sandbox_reset"]) == 1


def test_demo_and_disabled_and_unauthenticated_reset_are_hidden(client, qa_db, monkeypatch):
    assert client.post(RESET, headers=login(client, tag="")).status_code == 404
    assert client.post(RESET).status_code == 401
    monkeypatch.setattr(qa_reset, "settings", replace(qa_db, qa_tools=False))
    for path in (RESET, BASE + "/qa/traces/a", BASE + "/qa/info"):
        response = client.post(path, content="{") if path == RESET else client.get(path)
        assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND"


def test_document_vectors_are_copied_and_photos_have_separate_real_files(qa_db):
    vector = "[" + ",".join(["0.5"] * 1024) + "]"
    missing_demo_photo = media.path(f"{seed.FEED_PHOTOS[0][0]}.jpg")
    missing_demo_photo.unlink(missing_ok=True)
    with transaction() as connection:
        connection.execute(text("UPDATE document_chunks SET embedding=CAST(:v AS vector),embedding_model='[TEST]' "
                                "WHERE org_id=:org"), {"v": vector, "org": seed.ORG})
        source = qa_orgs.template(connection)
        assert not missing_demo_photo.exists()
        assert all(r["embedding"] == vector for r in source["document_chunks"])
        connection.execute(text("UPDATE document_chunks SET embedding=NULL WHERE org_id=:org"),
                           {"org": qa_id("sj", seed.ORG)})
    # reset 경로도 같은 template 벡터를 쓰고, 기존 사진 파일은 원별로 남겨요.
    with transaction() as connection:
        org = QA_ORGS[0]
        connection.execute(text("UPDATE class_meetups SET status='open',fixed_slot_id=NULL WHERE org_id=:org"),
                           {"org": qa_id("sj", seed.ORG)})
        for table in qa_orgs.DELETE_ORDER:
            connection.execute(text(f"DELETE FROM {table} WHERE org_id=:org"), {"org": qa_id("sj", seed.ORG)})
        qa_orgs.populate(connection, org, source)
        assert connection.scalar(text("SELECT bool_and(embedding::text=:v) FROM document_chunks WHERE org_id=:org"),
                                 {"org": qa_id("sj", seed.ORG), "v": vector})
    photos = snapshot(qa_id("sj", seed.ORG))["feed_photos"]
    demo_paths = {p["storage_path"] for p in snapshot(seed.ORG)["feed_photos"]}
    assert len(photos) == len(snapshot(seed.ORG)["feed_photos"]) > 60
    for photo in photos:
        assert photo["storage_path"] not in demo_paths and media.path(photo["storage_path"]).is_file()
        assert photo["storage_path"].startswith(str(photo["id"]))


def test_request_trace_is_scoped_to_org(client, qa_db):
    trace = str(uuid4())
    response = create(client, login(client, role="parent01"), trace=trace)
    assert response.status_code == 202 and response.headers["X-Request-ID"] == trace
    own = client.get(f"{BASE}/qa/traces/{trace}", headers=login(client)).json()
    assert own["events"] and own["errors"] == []
    times = [e["created_at"] for e in own["events"]]
    assert times == sorted(times)
    assert client.get(f"{BASE}/qa/traces/{trace}", headers=login(client, "ym")).json()["events"] == []


@pytest.mark.parametrize("mode", ["mock", "db"])
def test_error_trace_is_safe_and_bounded_and_scoped(client, monkeypatch, request, mode):
    if mode == "db":
        request.getfixturevalue("qa_db")
        headers = login(client)
    else:
        monkeypatch.setattr(qa_reset, "settings", replace(config.settings, qa_tools=True))
        monkeypatch.setattr(qa_sandbox, "settings", replace(config.settings, qa_tools=True, data_backend="mock"))
        monkeypatch.setattr(request_id, "settings", replace(config.settings, qa_tools=True))
        headers = login(client, "")
    request_id.qa_errors.clear()
    def explode(user=Depends(current_user)):
        raise RuntimeError("[TEST] private input must stay out of response")
    route_count = len(app.router.routes)
    app.add_api_route("/_qa_test_error", explode, methods=["GET"])
    try:
        trace = str(uuid4())
        failed = client.get("/_qa_test_error", headers={**headers, "X-Request-ID": trace})
        assert failed.status_code == 500
        response = client.get(f"{BASE}/qa/traces/{trace}", headers=headers)
        assert response.status_code == 200 and len(response.json()["errors"]) == 1
        error = response.json()["errors"][0]
        assert error["status"] == 500 and error["error_type"] == "RuntimeError" and ":" in error["where"]
        assert "private input" not in failed.text + response.text + repr(request_id.qa_errors)
        if mode == "db":
            assert client.get(f"{BASE}/qa/traces/{trace}", headers=login(client, "ym")).json()["errors"] == []
        for _ in range(501):
            request_id.qa_errors.append(dict(request_id.qa_errors[-1]))
        assert len(request_id.qa_errors) == 500
        monkeypatch.setattr(request_id, "settings", replace(request_id.settings, qa_tools=False))
        before = list(request_id.qa_errors)
        client.get("/_qa_test_error", headers=headers)
        assert list(request_id.qa_errors) == before
    finally:
        del app.router.routes[route_count:]
        request_id.qa_errors.clear()


def test_mock_reset_empty_trace_validation_and_info(client, monkeypatch):
    from app.mock import accounts, consents as mock_consents, request_actions

    monkeypatch.setattr(backend, "accounts", accounts)
    monkeypatch.setattr(backend, "users", store)
    monkeypatch.setattr(backend, "consents", mock_consents)
    monkeypatch.setattr(backend, "request_actions", request_actions)
    teacher, parent = login(client, ""), login(client, "", "parent01")
    for module in (qa_reset, qa_sandbox):
        monkeypatch.setattr(module, "settings", replace(config.settings, qa_tools=True, data_backend="mock"))
    assert client.post(RESET, headers=teacher).status_code == 404
    trace = client.get(BASE + "/qa/traces/missing", headers=teacher)
    assert trace.status_code == 200 and trace.json() == {"trace_id": "missing", "events": [], "errors": []}
    assert client.get(BASE + "/qa/traces/" + "x" * 129, headers=teacher).status_code == 422
    assert client.get(BASE + "/qa/traces/missing").status_code == 401
    assert create(client, parent, tag="", trace="mock-live").status_code == 202
    assert client.get(BASE + "/qa/traces/mock-live", headers=teacher).json()["events"]
    assert client.get(BASE + "/qa/info").json()["migration"] is None


def test_info_is_public_allowlisted_and_reports_deployment(client, qa_db, monkeypatch):
    monkeypatch.setenv("GIT_SHA", "[TEST] abc123")
    monkeypatch.setenv("DEPLOYED_AT", "2026-11-27T12:00:00+09:00")
    response = client.get(BASE + "/qa/info")
    assert response.status_code == 200
    info = response.json()
    assert info["commit"] == "[TEST] abc123" and info["migration"] == "0079"
    assert info["deployed_at"] == "2026-11-27T12:00:00+09:00" and info["data_backend"] == "db"
    assert info["qa_orgs"] == [{key: org[key] for key in ("tag", "name", "login_prefix")} for org in QA_ORGS]
    assert not any(word in response.text.lower() for word in ("password", "secret", "key", "postgresql"))


def test_info_with_token_names_my_org_and_classrooms_for_console(client, qa_db):
    mine = client.get(BASE + "/qa/info", headers=login(client)).json()["me"]
    assert mine["role"] == "teacher" and mine["org_name"] == "QA 성주 원"
    assert {(c["id"], c["name"]) for c in mine["classrooms"]} == {
        (str(qa_id("sj", seed.CLASS_STAR)), "만 4세 별빛반"), (str(qa_id("sj", seed.CLASS_SUN)), "만 5세 햇님반")}
    # 틀린 토큰은 오류 대신 me=null이고, 다른 원 반은 섞이지 않아요.
    assert client.get(BASE + "/qa/info", headers={"Authorization": "Bearer [TEST] bad"}).json()["me"] is None
    ym = client.get(BASE + "/qa/info", headers=login(client, tag="ym")).json()["me"]
    assert str(qa_id("sj", seed.CLASS_STAR)) not in {c["id"] for c in ym["classrooms"]}


def test_console_page_only_on_qa_server(client, qa_db, monkeypatch):
    page = client.get(BASE + "/qa/console")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "유치온 QA 도구" in page.text and "/qa/sandbox/reset" in page.text
    assert "5. 가상 상담 녹음 올리기" in page.text
    url = BASE + "/qa/fixtures/consult-audio/"
    for name in ("consult-01.mp3", "consult-02.mp3"):
        audio = client.get(url + name)
        assert name in page.text and audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"
        assert audio.content == (qa_sandbox.FIXTURES / name).read_bytes()
    for name in ("missing.mp3", "scripts.json", "../scripts.json", "%2e%2e%2fconsult-01.mp3"):
        assert client.get(url + name).status_code == 404
    assert "/qa/console" not in client.get("/openapi.json").json()["paths"]
    off = replace(qa_db, qa_tools=False)
    for module in (qa_sandbox, qa_reset):
        monkeypatch.setattr(module, "settings", off)
    assert client.get(BASE + "/qa/console").status_code == 404
    assert client.get(url + "consult-01.mp3").status_code == 404


def test_console_uses_teacher_booking_and_recording_api(client, qa_db, monkeypatch):
    from app.core import consultation_notes, jobs
    from app.modules.cards import card_views
    from app.modules.consultations import notes as recordings
    monkeypatch.setattr(backend, "card_views", card_views)
    monkeypatch.setattr(backend, "consultation_notes", recordings)
    monkeypatch.setattr(consultation_notes, "settings", replace(qa_db, consultation_analyzer="stub"))
    monkeypatch.setattr(jobs, "settings", replace(qa_db, run_in="api"))
    headers = login(client)
    cards = client.get(BASE + "/cards?filter=done&kind=consult_slots&assignee=me&request_type=consultation&size=100&page=1",
                       headers=headers).json()["items"]
    rid = str(qa_id("sj", seed.demo_id("7b1")))
    assert rid in {card["request_id"] for card in cards}
    booking = client.get(BASE + "/requests/" + rid, headers=headers).json()["consultation"]["booking"]
    url = BASE + "/consultations/" + booking["id"]
    audio = client.get(BASE + "/qa/fixtures/consult-audio/consult-01.mp3").content
    accepted = client.post(url + "/recordings", headers=headers, files={"file": ("consult-01.mp3", audio, "audio/mpeg")})
    assert accepted.status_code == 202, accepted.text
    assert client.get(url + "/note", headers=headers).json()["status"] == "draft"


def test_empty_password_or_disabled_seed_leaves_demo_intact(seeded_db, monkeypatch):
    before = snapshot(seed.ORG)
    for enabled, password in ((True, ""), (False, secrets.token_urlsafe(20))):
        monkeypatch.setenv("QA_PASSWORD", password)
        assert config.load_settings().qa_password == password
        monkeypatch.setattr(qa_orgs, "settings", replace(config.settings, qa_tools=enabled, qa_password=password))
        with transaction() as connection:
            qa_orgs.seed_qa_orgs(connection)
            assert connection.scalar(text("SELECT count(*) FROM organizations")) == 2
        assert snapshot(seed.ORG) == before
        with transaction() as connection:
            seed_demo(connection)
        assert snapshot(seed.ORG) == before


def test_feed_reactions_qa_reset_cleans_cross_org_references_and_keeps_other_pairs(client, qa_db):
    seeded = snapshot(qa_id("sj", seed.ORG))  # 시드가 넣은 댓글·좋아요는 되돌린 뒤에도 그대로 있어야 해요.
    with transaction() as connection:
        for tag in ("sj", "ym"):
            args = {"org": qa_id(tag, seed.NEIGHBORHOOD_ORG), "post": qa_id(tag, seed.demo_id("e05")),
                    "user": qa_id(tag, seed.NEIGHBORHOOD_PARENT)}
            connection.execute(text("INSERT INTO feed_likes(org_id,post_id,user_id) VALUES (:org,:post,:user)"), args)
            connection.execute(text("INSERT INTO feed_comments(org_id,post_id,author_id,body) VALUES (:org,:post,:user,'[TEST] 이웃 댓글')"), args)
            own = {"org": qa_id(tag, seed.ORG), "post": qa_id(tag, seed.demo_id("e06")), "user": qa_id(tag, seed.PARENT)}
            connection.execute(text("INSERT INTO feed_likes(org_id,post_id,user_id) VALUES (:org,:post,:user)"), own)
            connection.execute(text("INSERT INTO feed_comments(org_id,post_id,author_id,body) VALUES (:org,:post,:user,'[TEST] 본원 댓글')"), own)
    others = {org: snapshot(org) for org in (qa_id("ym", seed.ORG), qa_id("ym", seed.NEIGHBORHOOD_ORG))}
    response = client.post(RESET, headers=login(client, role="parent01"))
    assert response.status_code == 200, response.text
    assert len(snapshot(qa_id("sj", seed.ORG))["feed_comment_likes"]) == len(seeded["feed_comment_likes"]) > 0
    for table in ("feed_likes", "feed_comments"):
        assert response.json()["deleted"][table] == len(seeded[table]) + 1
        assert len(snapshot(qa_id("sj", seed.ORG))[table]) == len(seeded[table])
        assert snapshot(qa_id("sj", seed.NEIGHBORHOOD_ORG))[table] == []
    assert not any("[TEST]" in row["body"] for row in snapshot(qa_id("sj", seed.ORG))["feed_comments"])
    assert {org: snapshot(org) for org in others} == others


def test_qa_reset_signup_rows_orphan_accounts_and_shared_account_isolation(client, qa_db, monkeypatch):
    from app.modules.accounts import accounts

    org, other = qa_id("sj", seed.ORG), qa_id("ym", seed.ORG)
    only, pending, shared, unrelated = [accounts.create_account(f"0102222000{i}", "[가상] QA 가입자", "[TEST] hash", None)
                                       for i in range(4)]
    for account in (only, pending, shared, unrelated):
        accounts.start_phone(account.phone)
    with transaction() as connection:
        for account, org_id in ((only, org), (shared, org), (shared, other)):
            connection.execute(text("""INSERT INTO users(org_id,role,display_name,account_id)
                VALUES (:org,'teacher','[가상] QA 가입 선생님',:account)"""), {"org": org_id, "account": account.id})
        connection.execute(text("UPDATE accounts SET join_failures=ARRAY[now()] WHERE id=ANY(:ids)"),
                           {"ids": [only.id, pending.id, shared.id]})
        for account, tag, kind in ((only, "sj", "teacher"), (pending, "sj", "guardian"), (shared, "ym", "guardian")):
            invite_id = connection.scalar(text("""INSERT INTO invites(org_id,kind,phone,child_id,relation,code_hash,
                expires_at,created_by,used_by_account,used_at) VALUES (:org,:kind,:phone,:child,:relation,:hash,
                now()+interval '7 days',:creator,:used_by,:used_at) RETURNING id"""),
                {"org": qa_id(tag, seed.ORG), "kind": kind, "phone": account.phone,
                 "child": qa_id(tag, seed.CHILD) if kind == "guardian" else None,
                 "relation": "mother" if kind == "guardian" else None, "hash": str(uuid4()),
                 "creator": qa_id(tag, seed.TEACHER), "used_by": only.id if kind == "teacher" else None,
                 "used_at": store.now() if kind == "teacher" else None})
            if kind == "guardian":
                connection.execute(text("""INSERT INTO join_requests(org_id,invite_id,account_id,child_id,relation)
                    VALUES (:org,:invite,:account,:child,'mother')"""), {"org": qa_id(tag, seed.ORG),
                    "invite": invite_id, "account": account.id, "child": qa_id(tag, seed.CHILD)})
    headers = login(client)
    before, other_before = snapshot(org), snapshot(other)
    shared_before = accounts.get_account(shared.id)
    with monkeypatch.context() as failed:
        def fail(*args):
            raise RuntimeError("[TEST] 가입 자료 초기화 뒤 재시드 실패")
        failed.setattr(qa_orgs, "populate", fail)
        assert client.post(RESET, headers=headers).status_code == 500
    assert snapshot(org) == before and accounts.get_account(only.id) is not None
    response = client.post(RESET, headers=headers)
    assert response.status_code == 200, response.text
    deleted = response.json()["deleted"]
    assert deleted["invites"] == 2 + SIGNUP_ROWS["invites"] and deleted["join_requests"] == 1 + SIGNUP_ROWS["join_requests"]
    assert accounts.get_account(only.id) is None and accounts.get_account(pending.id) is None
    assert accounts.get_account(shared.id) == shared_before
    assert accounts.get_account(unrelated.id) == unrelated
    assert snapshot(other) == other_before
    with transaction() as connection:
        phones = set(connection.scalars(text("SELECT phone FROM phone_verifications")))
        assert only.phone not in phones and pending.phone not in phones
        assert {shared.phone, unrelated.phone} <= phones


def test_reset_gives_lived_in_org_and_todays_note_flow_still_runs(client, qa_db, monkeypatch):
    from app.modules.feed import feed

    monkeypatch.setattr(backend, "feed", feed)
    teacher, parent = login(client, "tw"), login(client, "tw", "parent01")
    assert client.post(RESET, headers=teacher).status_code == 200
    org, today = qa_id("tw", seed.ORG), store.now().date()
    state = snapshot(org)
    # 지난 알림장은 차 있고 오늘 것은 비어 있어요.
    assert len(state["daily_notes"]) == 400 and all(n["note_date"] < today for n in state["daily_notes"])
    # 사진 파일은 원마다 따로 있고, 버스 도착 기록의 정류장 ID도 이 원 것으로 바뀌어 있어요.
    demo_paths = {p["storage_path"] for p in snapshot(seed.ORG)["class_photos"]}
    assert len(state["class_photos"]) == 36
    assert all(p["storage_path"] not in demo_paths and media.path(p["storage_path"]).is_file()
               for p in state["class_photos"])
    stops = {str(s["id"]) for s in state["bus_stops"]}
    assert state["bus_runs"] and all(set(run["stop_arrivals"]) == stops for run in state["bus_runs"])
    # 성장 영상이 세는 사진: 원 글과 반 글에서 우리 아이가 태그된 사진을 합쳐 3장 이상.
    child = {"child_id": str(qa_id("tw", seed.CHILD))}
    albums = [client.get(f"{BASE}/{path}/albums", headers=parent, params=child) for path in (
        f"organizations/{org}", f"classrooms/{qa_id('tw', seed.CLASS_STAR)}")]
    assert all(a.status_code == 200 for a in albums) and sum(a.json()["total"] for a in albums) >= 3
    # 오늘 알림장 대표 흐름: 입력 → 초안(대역) → 확인 → 발송.
    classroom = str(qa_id("tw", seed.CLASS_STAR))
    draft = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": classroom, "note_date": today.isoformat(), "activities": "[TEST] 산책했어요.", "supplies": "없음"})
    assert draft.status_code == 202, draft.text
    notes = client.get(BASE + "/daily-notes", headers=teacher,
                       params={"date": today.isoformat(), "classroom_id": classroom, "size": 50}).json()
    assert notes["total"] == 20
    for note in notes["items"]:
        confirmed = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "resolved_checks": [check["id"] for check in note["open_checks"]], "confirm": True})
        assert confirmed.status_code == 200, confirmed.text
    sent = client.post(BASE + "/daily-notes/send", headers=teacher,
                       json={"classroom_id": classroom, "note_date": today.isoformat()})
    assert sent.status_code == 200 and sent.json() == {"sent_count": 20}, sent.text
    mine = client.get(BASE + "/daily-notes", headers=parent, params={"date": today.isoformat()}).json()
    assert mine["total"] == 1


def test_reset_restores_signup_states_and_fixed_codes_work(client, qa_db):
    from datetime import date
    from types import SimpleNamespace
    from app.core.errors import ApiError
    from app.modules.accounts import accounts, invites
    from db.seeds import signup_states

    org, teacher = qa_id("sj", seed.ORG), SimpleNamespace(id=qa_id("sj", seed.TEACHER), org_id=qa_id("sj", seed.ORG), role="teacher")

    def states():
        with transaction() as connection:
            rows = connection.execute(text("""SELECT i.kind,i.used_at IS NOT NULL,i.revoked_at IS NOT NULL,i.expires_at>now(),j.status
                FROM invites i LEFT JOIN join_requests j ON j.invite_id=i.id WHERE i.org_id=:org"""), {"org": org}).all()
            return sorted(map(tuple, rows), key=str)

    first = states()
    # 안 쓴 초대 4(선생님 1·보호자 2·기한 지남 1), 취소 1, 요청 대기 2·거절 1·승인 1, 선생님으로 들어온 1
    assert len(first) == 10 and [r[4] for r in first].count("pending") == 2
    assert ("guardian", False, False, False, None) in first and ("teacher", False, True, True, None) in first
    assert {r["child_name"] for r in invites.requests(teacher)} == {"라온", "마루"}
    with transaction() as connection:
        assert connection.scalar(text("""SELECT count(*) FROM notifications WHERE org_id=:org AND kind='join_requested'
            AND recipient_id=:teacher"""), {"org": org, "teacher": teacher.id}) == 2
        assert connection.scalar(text("SELECT count(*) FROM accounts WHERE kakao_id=:kakao AND password_hash IS NULL"),
                                 {"kakao": signup_states.kakao_id("sj")}) == 1
    # 안내 표의 번호·코드·생년월일로 실제 가입 길을 탈 수 있어요. 비밀번호는 QA 비밀번호예요.
    father = accounts.by_phone(signup_states.phone("sj", 3))
    assert users.password_matches(father.password_hash, qa_sandbox.settings.qa_password)
    for label in ("LATE", "CNCL"):
        with pytest.raises(ApiError) as error:
            invites.join(father, SimpleNamespace(code=signup_states.code("sj", label), child_birth_date=date(2022, 6, 6)))
        assert error.value.code == "INVITE_INVALID"
    _, request = invites.join(father, SimpleNamespace(code=signup_states.code("sj", "PAPA"), child_birth_date=date(2022, 5, 5)))
    assert request["child_name"] == "나래" and request["status"] == "pending"
    assert invites.decide(teacher, request["id"], True)["status"] == "approved"
    both = accounts.memberships(accounts.by_phone(signup_states.phone("sj", 10)).id)
    assert {(m["org_name"], m["role"]) for m in both} == {("QA 성주 원", "teacher"), ("QA 성주 원 이웃원", "parent")}
    assert accounts.by_phone(signup_states.phone("sj", 12)) is None
    # 다른 원은 번호·코드가 달라 서로 건드리지 않고, 되돌리면 쓴 초대가 처음 상태로 돌아와요.
    assert signup_states.code("ym", "PAPA") != signup_states.code("sj", "PAPA")
    assert states() != first
    assert client.post(RESET, headers=login(client)).status_code == 200
    assert states() == first and accounts.memberships(father.id) == []
