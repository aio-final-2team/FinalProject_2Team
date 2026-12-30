"""실제 DB에서 백그라운드 상태·writer 경계·원자적 저장을 검사한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4
import json
from threading import Event

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.auth import issue_token
from app.core.schedule import KST
from app.core import users
from app.mock import seed
from app.modules.daily_notes import runner, stub_writer

BASE = "/api/v1"


def booked_lunch(connection, document, day, name):
    from app.modules.documents.menu_jobs import insert
    connection.execute(text("DELETE FROM menu_book WHERE org_id=:org AND document_id=:doc"),
                       dict(org=seed.ORG, doc=document))
    insert(connection, seed.ORG, document, [dict(day=day, meal="점심", status="pending", legend={},
        dishes=[dict(name=name, marks="", numbers=[])], evidence={"lines": []})])


@pytest.fixture
def teacher(db_client, seeded_db):
    with seeded_db.begin() as conn:
        booked_lunch(conn, seed.MENU, datetime.now(KST).date(), "카레라이스")
    return {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}


def batch():
    return {"classroom_id": str(seed.CLASS_STAR), "note_date": datetime.now(KST).date().isoformat()}


def draft(db_client, teacher, **extra):
    return db_client.post(BASE + "/daily-notes/drafts", headers=teacher,
                          json={**batch(), "activities": "[TEST] 블록 놀이", "supplies": "내일 실내화", **extra})


def notes(db_client, teacher):
    response = db_client.get(BASE + "/daily-notes", headers=teacher,
                             params={"date": batch()["note_date"], "classroom_id": str(seed.CLASS_STAR)})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def set_writer(monkeypatch, writer):
    # 실제 import 경로 설정을 거쳐 시험용 입구 함수를 호출한다.
    monkeypatch.setattr(stub_writer, "test_write", writer, raising=False)
    monkeypatch.setattr(runner, "settings", replace(runner.settings,
                                                  daily_note_writer="app.modules.daily_notes.stub_writer:test_write"))


def test_payload_care_pickup_time_is_exact_or_null_for_legacy(db_client, seeded_db):
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    created = []
    for value in ("16:30", None):
        response = db_client.post(BASE + "/requests", headers=parent, json={
            "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "pickup",
            "body": "[TEST] 원문에는 17:00이 있지만 추출하지 않아요", "pickup_time": value})
        assert response.status_code == 202, response.text
        created.append(response.json()["request"]["id"])
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET care_detail=care_detail-'pickup_time' WHERE id=:id"), {"id": created[1]})
    with seeded_db.connect() as connection:
        payload = runner._payload(connection, {
            "id": uuid4(), "org_id": seed.ORG, "classroom_id": seed.CLASS_STAR, "author_id": seed.TEACHER,
            "note_date": datetime.now(KST).date(), "activities": "[TEST] 놀이", "supplies": "수건", "child_memos": []})
        expected_age = connection.scalar(text("SELECT age_group FROM classrooms WHERE id=:id"), {"id": seed.CLASS_STAR})
    assert payload["classroom"]["age_group"] == expected_age
    requests = next(c["requests"] for c in payload["children"] if c["child_id"] == str(seed.CHILD))
    by_id = {r["request_id"]: r for r in requests}
    assert [by_id[rid]["care"]["pickup_time"] for rid in created] == ["16:30", None]


@pytest.mark.parametrize("regenerating", [False, True])
def test_request_received_during_writer_is_kept_as_missed_check_at_save(db_client, teacher, monkeypatch, regenerating):
    started, release = Event(), Event()
    input_id = draft(db_client, teacher).json()["input_id"] if regenerating else None

    def writer(payload):
        started.set()
        assert release.wait(15)
        return stub_writer.write(payload)

    set_writer(monkeypatch, writer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lambda: db_client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher)
                             if regenerating else draft(db_client, teacher))
        try:
            assert started.wait(15)
            parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
            created = db_client.post(BASE + "/requests", headers=parent, json={
                "client_request_id": f"late-writer-{regenerating}", "child_id": str(seed.CHILD),
                "type": "medication", "body": "[TEST] 작성 중 새 투약 요청"})
            assert created.status_code == 202, created.text
            request_id = created.json()["request"]["id"]
            pending = next((n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD)), None)
            original_check = next(c for c in pending["open_checks"] if c["request_id"] == request_id) if pending else None
        finally:
            release.set()
        assert future.result(timeout=15).status_code == 202
    note = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    checks = [c for c in note["open_checks"] if c["request_id"] == request_id]
    assert note["status"] == "needs_check" and len(checks) == 1
    assert checks[0]["kind"] == "sensitive"
    if original_check:
        assert checks[0]["id"] != original_check["id"]
        assert {**checks[0], "id": original_check["id"]} == original_check
    [line] = [line for line in note["content"]["items"] if line["source"]["request_id"] == request_id]
    assert checks[0]["sentence"] == line["value"] == "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."


@pytest.mark.parametrize("change", ["update", "cancel", "reject"])
def test_care_change_during_writer_uses_latest_request(db_client, teacher, monkeypatch, change):
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    rid = db_client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": f"[TEST] writer-{change}", "child_id": str(seed.CHILD), "type": "medication",
        "body": "[TEST] 작성 전 투약", "medication_name": "[TEST] 시럽", "medication_dose": "2mL",
        "medication_time": "점심 뒤"}).json()["request"]["id"]
    started, release = Event(), Event()

    def writer(payload):
        started.set()
        assert release.wait(15)
        return stub_writer.write(payload)

    set_writer(monkeypatch, writer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(draft, db_client, teacher)
        try:
            assert started.wait(15)
            if change == "update":
                response = db_client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                    json={"version": 1, "medication_dose": "[TEST] 3mL"})
            elif change == "cancel":
                response = db_client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
            else:
                response = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                    json={"version": 1, "decision": "reject", "reason_text": "[TEST] 반려"})
            assert response.status_code == 200, response.text
        finally:
            release.set()
        assert future.result(timeout=15).status_code == 202
    note = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    lines = [line for line in note["content"]["items"] if line["source"]["request_id"] == rid]
    checks = [c for c in note["open_checks"] if c["request_id"] == rid]
    if change == "update":
        assert len(lines) == len(checks) == 1 and "3mL" in lines[0]["value"]
        assert checks[0]["sentence"] == lines[0]["value"]
    else:
        assert lines == checks == []


@pytest.mark.parametrize("change", ["update", "cancel", "reject"])
def test_care_change_waits_for_input_lock_before_first_note_exists(db_client, teacher, monkeypatch, change):
    from app.modules.daily_notes import notes as db_notes

    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    rid = db_client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": f"[TEST] save-{change}", "child_id": str(seed.CHILD), "type": "medication",
        "body": "[TEST] 저장 중 변경", "medication_name": "[TEST] 시럽", "medication_dose": "2mL",
        "medication_time": "점심 뒤"}).json()["request"]["id"]
    saving, changing, release = Event(), Event(), Event()
    original_payload, original_change = runner._payload, db_notes.care_changed
    calls = 0

    def payload(connection, entry):
        nonlocal calls
        result = original_payload(connection, entry)
        calls += 1
        if calls == 2:  # 입력은 잠갔고 최신 요청도 읽었지만, 아이 알림장 INSERT 전이다.
            saving.set()
            assert release.wait(15)
        return result

    def care_changed(*args):
        changing.set()
        return original_change(*args)

    def change_request():
        if change == "update":
            return db_client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                json={"version": 1, "medication_dose": "[TEST] 3mL"})
        if change == "cancel":
            return db_client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
        return db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
            json={"version": 1, "decision": "reject", "reason_text": "[TEST] 반려"})

    monkeypatch.setattr(runner, "_payload", payload)
    monkeypatch.setattr(db_notes, "care_changed", care_changed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        drafted = pool.submit(draft, db_client, teacher)
        try:
            assert saving.wait(15)
            changed = pool.submit(change_request)
            assert changing.wait(15)
            with pytest.raises(TimeoutError):
                changed.result(timeout=0.2)
        finally:
            release.set()
        assert drafted.result(timeout=15).status_code == 202
        assert changed.result(timeout=15).status_code == 200
    note = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    lines = [line for line in note["content"]["items"] if line["source"]["request_id"] == rid]
    checks = [c for c in note["open_checks"] if c["request_id"] == rid]
    assert note["status"] == ("needs_check" if change == "update" else "draft") and note["confirmed_at"] is None
    if change == "update":
        assert len(lines) == len(checks) == 1 and "3mL" in lines[0]["value"]
        assert checks[0]["sentence"] == lines[0]["value"]
    else:
        assert lines == checks == []


def test_startup_recovers_running_and_queued_without_replaying_finished(seeded_db, monkeypatch):
    from app import backend, main
    from app.api.schemas.actions import NoteDraftIn
    from app.modules.daily_notes import notes as db_notes

    monkeypatch.setattr(main, "settings", replace(main.settings, data_backend="db"))
    monkeypatch.setattr(backend, "users", users)
    monkeypatch.setattr(backend, "notes", db_notes)
    user = users.get_user(seed.TEACHER)
    ids = {}
    for index, status in enumerate(("running", "queued", "succeeded", "failed")):
        body = NoteDraftIn.model_validate({**batch(), "note_date": f"2026-11-{16 + index}",
                                          "activities": "[TEST] 복구", "supplies": "수건"})
        result, _ = db_notes.draft(user, body, BackgroundTasks())
        ids[status] = result["input_id"]
        with seeded_db.begin() as connection:
            connection.execute(text("UPDATE daily_note_inputs SET draft_status=:status WHERE id=:id"),
                               {"status": status, "id": result["input_id"]})
    started, release = Event(), Event()
    captured = []

    def writer(payload):
        captured.append(payload["input_id"])
        started.set()
        assert release.wait(15)
        return stub_writer.write(payload)

    set_writer(monkeypatch, writer)
    with TestClient(main.app) as client:
        try:
            assert started.wait(15)
            # writer가 끝나지 않아도 앱은 요청을 받는다. 두 번째 복구는 아직 queued다.
            assert client.get("/health").status_code == 200
            with seeded_db.connect() as connection:
                states = dict(connection.execute(text("SELECT id, draft_status FROM daily_note_inputs")).all())
            assert sorted(states[ids[s]] for s in ("running", "queued")) == ["queued", "running"]
        finally:
            release.set()
    assert set(captured) == {str(ids["running"]), str(ids["queued"])} and len(captured) == 2
    with seeded_db.connect() as connection:
        states = dict(connection.execute(text("SELECT id, draft_status FROM daily_note_inputs")).all())
        assert all(states[ids[s]] == "succeeded" for s in ("running", "queued", "succeeded"))
        assert states[ids["failed"]] == "failed"
        assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 40
        assert connection.scalar(text("SELECT count(*) FROM cards WHERE subject_type='daily_note_batch'")) == 4
        # 멈춘 running 하나만 점검 작업(시스템)이 되돌린 이력으로 남는다.
        assert connection.execute(text("""
            SELECT actor_type, detail->>'selected_strategy', (detail->>'retry_count')::int FROM events
            WHERE action='agent_requeued' AND card_id IN (
                SELECT id FROM cards WHERE subject_type='daily_note_batch')
        """)).all() == [("system", "requeue_stale", 1)]
    with TestClient(main.app):
        pass
    assert len(captured) == 2


def test_writer_timeout_fails_job_and_discards_late_result(db_client, teacher, seeded_db, monkeypatch):
    release, finished = Event(), Event()

    def writer(payload):
        assert release.wait(15)
        result = stub_writer.write(payload)
        finished.set()
        return result

    set_writer(monkeypatch, writer)
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer_timeout=0.05))
    try:
        response = draft(db_client, teacher)
        status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
        assert status["draft_status"] == "failed" and status["error"]["code"] == "UPSTREAM_UNAVAILABLE"
        assert not finished.is_set()
        blocked = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
        assert blocked.status_code == 409 and blocked.json()["error"]["details"]["blocked"] == []
    finally:
        release.set()
        assert finished.wait(15)
    assert notes(db_client, teacher) == []
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT draft_status FROM daily_note_inputs")) == "failed"
        assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 0


def test_writer_can_round_trip_json_input_and_output(db_client, teacher, monkeypatch):
    def writer(payload):
        decoded = json.loads(json.dumps(payload))
        assert decoded == payload
        assert isinstance(decoded["input_id"], str) and decoded["note_date"] == batch()["note_date"]
        assert decoded["classroom"]["id"] == str(seed.CLASS_STAR)
        child = next(c for c in decoded["children"] if c["child_id"] == str(seed.CHILD))
        assert child["memo"] == "[TEST] 아이 메모"
        assert child["requests"] == []  # 하늘의 기침 문의는 알림장 재료가 아니에요
        other = next(c for c in decoded["children"] if c["child_id"] == str(seed.demo_id("503")))
        assert [{k: v for k, v in req.items() if k != "care"} for req in other["requests"]] == [{"request_id": str(seed.REQUEST_PICKUP), "type": "pickup", "text": "오늘 할머니가 데리러 가요",
                                      "result_line": None}]  # 완료 전이라 처리 결과가 없어요
        assert other["requests"][0]["care"]["completed_at"] is None
        assert other["requests"][0]["care"]["pickup_name"] is None  # 기존 시드는 구조화 인계자 없이 원문만 있어요
        assert decoded["menu"]["document_id"] == str(seed.MENU)
        return json.loads(json.dumps(stub_writer.write(decoded)))

    set_writer(monkeypatch, writer)
    response = draft(db_client, teacher, child_memos=[{"child_id": str(seed.CHILD), "memo": "[TEST] 아이 메모"}])
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
    assert status["draft_status"] == "succeeded" and len(notes(db_client, teacher)) == 20
    child = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    assert any(l["key"] == "child" and l["value"] == "[TEST] 아이 메모" for l in child["content"]["items"])


def test_background_claims_running_and_deduplicates_concurrent_input(db_client, teacher, seeded_db, monkeypatch):
    started, release = Event(), Event()
    captured = []

    def writer(payload):
        captured.append(payload)
        started.set()
        assert release.wait(15)
        return stub_writer.write(payload)

    set_writer(monkeypatch, writer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(draft, db_client, teacher)
        try:
            assert started.wait(15)
            with seeded_db.connect() as connection:
                entry = connection.execute(text("SELECT * FROM daily_note_inputs")).mappings().one()
                assert entry["draft_status"] == "running"
                assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 0
            duplicate = draft(db_client, teacher, activities="중복 입력")
            assert duplicate.status_code == 200 and duplicate.json()["draft_status"] == "running"
            assert duplicate.json()["input_id"] == str(entry["id"])
            blocked = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
            assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "NOTE_BATCH_BLOCKED"
            # 중복 runner도 writer를 두 번 실행하지 않는다.
            runner.run_daily_note_drafts(entry["id"])
        finally:
            release.set()
        response = result.result(timeout=15)
    assert response.status_code == 202 and response.json()["draft_status"] == "queued"
    assert len(captured) == 1 and len(notes(db_client, teacher)) == 20
    payload = captured[0]
    assert set(payload) == {"input_id", "note_date", "classroom", "activities", "activity_items", "supplies",
                            "children", "menu", "roster_names", "mask_names", "memories", "next_school_day",
                            "closed_spans"}
    assert payload["activity_items"] == []
    assert payload["memories"] == []
    assert payload["classroom"] == {"id": str(seed.CLASS_STAR), "name": "만 4세 별빛반", "age_group": 4}
    assert set(payload["children"][0]) == {"child_id", "display_name", "memo", "requests"}
    assert payload["menu"]["document_id"] == str(seed.MENU)
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM daily_note_inputs")) == 1
        assert connection.scalar(text("SELECT count(*) FROM cards WHERE kind='daily_note'")) == 1
        assert connection.scalar(text("SELECT count(*) FROM events WHERE action='daily_note_drafted'")) == 20


@pytest.mark.parametrize("failure", ["child_exception", "missing", "duplicate", "invalid_content", "foreign_source"])
def test_one_child_failure_keeps_other_children_and_blocks_batch(db_client, teacher, monkeypatch, failure):
    original = stub_writer.write_child

    def write_child(payload, child, index):
        if child["child_id"] == str(seed.CHILD):
            raise RuntimeError("[TEST] 아이 하나 실패")
        return original(payload, child, index)

    if failure == "child_exception":
        monkeypatch.setattr(stub_writer, "write_child", write_child)
    else:
        def writer(payload):
            rows = stub_writer.write(payload)
            target = next(row for row in rows if row["child_id"] == str(seed.CHILD))
            if failure == "missing":
                rows.remove(target)
            elif failure == "duplicate":
                rows.append(target)
            elif failure == "invalid_content":
                target["content"] = {"items": [{"key": "unknown"}]}
            else:
                target["content"]["items"].append({"key": "day", "label": "출처", "value": "잘못된 출처",
                                                    "source": {"type": "request", "request_id": seed.REQUEST_PICKUP}})
            return rows
        set_writer(monkeypatch, writer)
    response = draft(db_client, teacher, child_memos=[{"child_id": str(seed.CHILD), "memo": "아이 메모"},
                                                     {"child_id": str(seed.demo_id("5401")), "memo": "성공 메모"}])
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
    assert status["draft_status"] == "succeeded"
    listed = notes(db_client, teacher)
    assert len(listed) == 20
    failed = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    assert [c["kind"] for c in failed["open_checks"]] == ["draft_failed"]
    assert UUID(failed["open_checks"][0]["id"]).version == 4
    assert failed["open_checks"][0]["request_id"] is None
    assert failed["status"] == "needs_check" and all(l["key"] != "child" for l in failed["content"]["items"])
    success = next(n for n in listed if n["child_id"] == str(seed.demo_id("5401")))
    assert any(l["key"] == "child" and l["value"] == "성공 메모" for l in success["content"]["items"])
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).status_code == 409


@pytest.mark.parametrize("foreign_source", [False, True])
def test_no_memo_drops_only_extra_child_line_after_source_validation(foreign_source):
    rid, child_id = str(uuid4()), str(uuid4())
    payload = {"activities": "[TEST] 반 활동", "supplies": "없음", "menu": None, "children": [
        {"child_id": child_id, "display_name": "[TEST] 아이", "memo": "", "requests": [
            {"request_id": rid, "type": "inquiry", "text": "[TEST] 문의 답변"}]}]}
    rows = stub_writer.write(payload)
    rows[0]["content"]["items"].append({"key": "child", "label": "[TEST] 아이 줄", "value": "[TEST] 덧붙인 줄",
        "source": {"type": "request", "request_id": str(uuid4())} if foreign_source else {"type": "teacher_input"}})
    [row] = runner._validated(rows, payload)
    if foreign_source:
        assert [check["kind"] for check in row["open_checks"]] == ["draft_failed"]
        assert all(line["key"] != "inquiry" for line in row["content"]["items"])
    else:
        assert [check["kind"] for check in row["open_checks"]] == ["date_check"]
        assert [line["key"] for line in row["content"]["items"]] == ["day", "inquiry"]
        assert row["content"]["items"][-1]["value"] == "[TEST] 문의 답변"


@pytest.mark.parametrize("path", ["missing.writer:write", "app.modules.daily_notes.stub_writer:missing", "bad-path"])
def test_bad_writer_configuration_marks_failed_with_safe_queryable_error(db_client, teacher, monkeypatch, path, seeded_db):
    monkeypatch.setattr(runner, "settings", replace(runner.settings, daily_note_writer=path))
    response = draft(db_client, teacher)
    assert response.status_code == 202
    status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
    assert status["draft_status"] == "failed" and status["error"]["code"] == "UPSTREAM_UNAVAILABLE"
    assert notes(db_client, teacher) == []
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM cards WHERE kind='daily_note'")) == 1
        # 아이별 이력은 없고, 반 묶음 카드에 작업 실패 한 줄만 남는다.
        assert connection.execute(text("""
            SELECT e.action,e.actor_type FROM events e JOIN cards c ON c.id=e.card_id
            WHERE c.subject_type='daily_note_batch' AND c.subject_id=:id
        """), {"id": response.json()["input_id"]}).all() == [("tool_failed", "system")]


def test_unknown_writer_check_preserves_draft_and_logs_only_kind(db_client, teacher, monkeypatch, caplog):
    def writer(payload):
        rows = stub_writer.write(payload)
        target = next(row for row in rows if row["child_id"] == str(seed.CHILD))
        target["open_checks"].append({"id": "future", "item_key": "child", "kind": "future_check",
                                      "problem": "[TEST] 설명은 그대로", "action": "[TEST] 할 일도 그대로",
                                      "sentence": "[TEST] 비공개 문장"})
        return rows

    set_writer(monkeypatch, writer)
    draft(db_client, teacher, child_memos=[{"child_id": str(seed.CHILD), "memo": "[TEST] 보존할 메모"}])
    child = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    assert child["status"] == "needs_check"
    # 모르는 종류는 검사 실패로 바꾸지 않고 일반 확인(sensitive) 버튼으로 두며 문제·할 일 문장을 살린다
    assert [c["kind"] for c in child["open_checks"]] == ["sensitive"]
    check = child["open_checks"][-1]
    assert check["problem"] == "[TEST] 설명은 그대로" and check["sentence"] == "[TEST] 비공개 문장"
    assert check["action"] == "[TEST] 할 일도 그대로"
    assert any(line["value"] == "[TEST] 보존할 메모" for line in child["content"]["items"])
    assert "future_check" in caplog.text
    assert all(value not in caplog.text for value in ("보존할 메모", "설명은 그대로", "할 일도 그대로", "비공개 문장"))


@pytest.mark.parametrize("memo", ["열이 났음", "넘어져 다침", "약 먹음"])
def test_sensitive_memo_is_verbatim_with_one_check(db_client, teacher, memo):
    draft(db_client, teacher, child_memos=[{"child_id": str(seed.CHILD), "memo": memo}])
    child = next(n for n in notes(db_client, teacher) if n["child_id"] == str(seed.CHILD))
    assert [l["value"] for l in child["content"]["items"] if l["key"] == "child"] == [memo]
    checks = [c for c in child["open_checks"] if c["kind"] == "sensitive"]
    assert len(checks) == 1 and checks[0]["sentence"] == memo


@pytest.mark.parametrize("seconds,included", [(-1, False), (0, True), (86399, True), (86400, False)])
def test_requests_use_kst_day_boundaries(db_client, teacher, seeded_db, seconds, included):
    start = datetime.combine(datetime.now(KST).date(), time.min, KST)
    medication = seed.demo_id("7201")  # GR-01 투약 요청
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE requests SET created_at=:at,care_date=CASE WHEN care_date IS NULL THEN NULL ELSE ((:at) AT TIME ZONE 'Asia/Seoul')::date END WHERE id=:id"),
                           {"id": medication, "at": (start + timedelta(seconds=seconds)).astimezone(UTC)})
    draft(db_client, teacher)
    ids = {l["source"]["request_id"] for n in notes(db_client, teacher) for l in n["content"]["items"]}
    assert (str(medication) in ids) is included


@pytest.mark.parametrize("mismatch", ["classroom", "child", "guardian", "inquiry", "consultation", "complaint"])
def test_unrelated_requests_never_enter_writer(db_client, teacher, seeded_db, mismatch):
    """그대로면 누락 확인으로 남는 귀가 요청을 바꿔, 문의·상담·민원·범위 밖은 줄도 확인도 없음을 봐요."""
    sql, value = {"classroom": ("classroom_id", seed.CLASS_SUN), "child": ("child_id", seed.CHILD_OTHER),
                  "guardian": ("requester_id", seed.TEACHER)}.get(mismatch, ("type", mismatch))
    with seeded_db.begin() as connection:
        connection.execute(text(f"UPDATE requests SET {sql}=:value WHERE id=:id"),
                           {"id": seed.REQUEST_PICKUP, "value": value})
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    assert all(l["source"]["request_id"] != str(seed.REQUEST_PICKUP) for n in listed for l in n["content"]["items"])
    assert all(c.get("request_id") != str(seed.REQUEST_PICKUP) for n in listed for c in n["open_checks"])


@pytest.mark.parametrize("excluded", ["missing", "staff", "future", "expired", "other_class", "failed"])
def test_menu_is_nullable_and_excludes_unusable_documents(db_client, teacher, seeded_db, excluded):
    with seeded_db.begin() as connection:
        if excluded == "missing":
            connection.execute(text("DELETE FROM documents WHERE id=:id"), {"id": seed.MENU})
        elif excluded == "other_class":
            connection.execute(text("INSERT INTO document_classrooms (document_id,org_id,classroom_id) VALUES (:id,:org,:class)"),
                               {"id": seed.MENU, "org": seed.ORG, "class": seed.CLASS_SUN})
        else:
            column, value = {"staff": ("visibility", "staff"), "failed": ("ingest_status", "failed"),
                             "future": ("effective_from", datetime.now(KST).date() + timedelta(days=1)),
                             "expired": ("effective_to", datetime.now(KST).date() - timedelta(days=1))}[excluded]
            connection.execute(text(f"UPDATE documents SET {column}=:value WHERE id=:id"), {"id": seed.MENU, "value": value})
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    assert len(listed) == 20 and all(l["key"] != "meal" for n in listed for l in n["content"]["items"])


def test_menu_with_that_days_row_wins_over_newer_preview(db_client, teacher, seeded_db):
    today = datetime.now(KST).date()
    with seeded_db.begin() as connection:
        connection.execute(text("UPDATE documents SET effective_from=:day WHERE id=:id"),
                           {"id": seed.MENU, "day": today - timedelta(days=3)})
        connection.execute(text("UPDATE document_chunks SET content=:content WHERE document_id=:id"), {
            "id": seed.MENU, "content": f"| 날짜 | 점심 |\n| --- | --- |\n| {today:%m-%d}(오늘) | [TEST] 그날 점심 |"})
        booked_lunch(connection, seed.MENU, today, "[TEST] 그날 점심")
        preview = connection.scalar(text("""
            INSERT INTO documents (org_id,title,doc_type,source,effective_from,ingest_status,content_sha256)
            VALUES (:org,'[TEST] 다음 주 식단 미리보기','menu','virtual',:day,'succeeded','test-preview') RETURNING id
        """), {"org": seed.ORG, "day": today - timedelta(days=1)})
        connection.execute(text("INSERT INTO document_chunks (document_id,org_id,chunk_index,content) VALUES (:id,:org,0,:content)"),
                           {"id": preview, "org": seed.ORG,
                            "content": f"| 날짜 | 점심 |\n| --- | --- |\n| {today + timedelta(days=7):%m-%d}(다음 주) | [TEST] 다음 주 점심 |"})
        booked_lunch(connection, preview, today + timedelta(days=7), "[TEST] 다음 주 점심")
    draft(db_client, teacher)
    meals = [l for n in notes(db_client, teacher) for l in n["content"]["items"] if l["key"] == "meal"]
    assert meals and all(l["source"]["document_id"] == str(seed.MENU) and l["value"] == "점심: [TEST] 그날 점심"
                         for l in meals)


@pytest.mark.parametrize("written", ["{0.month}월 {0.day}일", "{0:%m/%d}(오늘)", None])
def test_menu_day_written_differently_or_missing(db_client, teacher, seeded_db, written):
    """날짜를 다르게 적은 식단표도 읽고, 그날 줄이 없으면(방학) 표 원문을 알림장에 싣지 않아요."""
    today = datetime.now(KST).date()
    day = written.format(today) if written else f"{today + timedelta(days=7):%m-%d}"
    with seeded_db.begin() as connection:
        booked_lunch(connection, seed.MENU, today if written else today + timedelta(days=7), "[TEST] 카레")
        connection.execute(text("UPDATE document_chunks SET content=:content WHERE document_id=:id"), {
            "id": seed.MENU, "content": f"## [TEST] 주간 식단표\n| 날짜 | 점심 |\n| --- | --- |\n| {day} | [TEST] 카레 |\n- 원산지 안내"})
    draft(db_client, teacher)
    listed = notes(db_client, teacher)
    meals = {l["value"] for n in listed for l in n["content"]["items"] if l["key"] == "meal"}
    assert len(listed) == 20 and meals == ({"점심: [TEST] 카레"} if written else set())


def test_notification_error_rolls_back_entire_batch(db_client, teacher, seeded_db):
    draft(db_client, teacher)
    for note in notes(db_client, teacher):
        assert db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]}).status_code == 200
    with seeded_db.begin() as connection:
        connection.execute(text("ALTER TABLE notifications ADD CONSTRAINT test_reject_notification CHECK (kind<>'note_sent')"))
    try:
        response = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
        assert response.status_code == 500 and response.json()["error"]["code"] == "INTERNAL_ERROR"
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM daily_notes WHERE status='ready'")) == 20
            assert connection.scalar(text("SELECT count(*) FROM notifications WHERE kind='note_sent'")) == 0
            assert connection.scalar(text("SELECT status FROM cards WHERE kind='daily_note'")) == "pending"
    finally:
        with seeded_db.begin() as connection:
            connection.execute(text("ALTER TABLE notifications DROP CONSTRAINT test_reject_notification"))


def test_note_save_error_rolls_back_all_children_and_marks_job_failed(db_client, teacher, seeded_db):
    with seeded_db.begin() as connection:
        connection.execute(text("""
            ALTER TABLE daily_notes ADD CONSTRAINT test_reject_child
            CHECK (child_id<>'00000000-0000-4000-8000-000000005401'::uuid)
        """))
    try:
        response = draft(db_client, teacher)
        assert response.status_code == 202
        status = db_client.get(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}", headers=teacher).json()
        assert status["draft_status"] == "failed" and status["error"]["code"] == "UPSTREAM_UNAVAILABLE"
        assert notes(db_client, teacher) == []
        with seeded_db.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM daily_notes")) == 0
            assert connection.execute(text("""
                SELECT e.action FROM events e JOIN cards c ON c.id=e.card_id
                WHERE c.subject_type='daily_note_batch' AND c.subject_id=:id
            """), {"id": response.json()["input_id"]}).scalars().all() == ["tool_failed"]
    finally:
        with seeded_db.begin() as connection:
            connection.execute(text("ALTER TABLE daily_notes DROP CONSTRAINT test_reject_child"))


def test_notification_uses_schedule_and_does_not_delay_parent_at_night(db_client, teacher, seeded_db, monkeypatch):
    from app.modules.daily_notes import notes as db_notes
    from app.core.schedule import deliver_after
    draft(db_client, teacher)
    for note in notes(db_client, teacher):
        db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]})
    calls = []

    def schedule(at, role, **kwargs):
        calls.append(role)
        return deliver_after(at, role, **kwargs)

    class Night(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 22, 23, 0, tzinfo=KST)

    monkeypatch.setattr(db_notes, "datetime", Night)
    monkeypatch.setattr(db_notes, "deliver_after", schedule)
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json()["sent_count"] == 20
    with seeded_db.connect() as connection:
        after = connection.scalars(text("SELECT deliver_after FROM notifications WHERE kind='note_sent'")).all()
    assert calls == ["parent"] * 18 and len(after) == 18
    assert all(at == Night.now() for at in after)


@pytest.fixture
def design_a(monkeypatch):
    from app.core import config

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))


def test_a_partial_failure_links_each_child_to_one_batch(db_client, teacher, seeded_db, design_a, monkeypatch):
    def partial(payload):
        return stub_writer.write(payload)[1:]

    set_writer(monkeypatch, partial)
    key = draft(db_client, teacher, supplies="").json()["input_id"]
    listed = notes(db_client, teacher)
    assert len(listed) == 20
    assert sum(any(c["kind"] == "draft_failed" for c in n["open_checks"]) for n in listed) == 1
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT count(*),count(DISTINCT r.card_id),count(DISTINCT r.child_id) FROM agent_reviews r
            JOIN daily_notes n ON (n.id,n.child_id,n.org_id)=(r.daily_note_id,r.child_id,r.org_id)
            JOIN cards c ON (c.id,c.subject_id)=(r.card_id,n.input_id)
            WHERE n.input_id=:id AND r.payload='{}' AND r.kind='daily_note' AND n.status NOT IN ('ready','sent')
        """), dict(id=key)).one() == (20, 1, 20)
    assert db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).status_code == 409


def test_a_processing_photo_status_only_and_no_automatic_close(db_client, teacher, seeded_db, design_a):
    from app.modules.daily_notes.day_close_tools import DayCloseToolbox

    day, pid = datetime.now(KST).date(), uuid4()
    with seeded_db.begin() as conn:
        conn.execute(text("""
            INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
            VALUES (:id,:org,:room,:teacher,:day,:path,'image/jpeg',10,:sha,'ready')
        """), dict(id=pid, org=seed.ORG, room=seed.CLASS_STAR, teacher=seed.TEACHER, day=day,
                   path=f"[TEST]/{pid}.jpg", sha="a"*64))
    items = [dict(title="[TEST] 활동", text="[TEST] 놀이", sources=["teacher"], confirmed=True, cover_photo_id=str(pid))]
    box = DayCloseToolbox(users.get_user(seed.TEACHER), seed.CLASS_STAR, day, BackgroundTasks())
    assert not box.call("start_drafts", activity_items=items)["ok"]
    assert draft(db_client, teacher, activity_items=items).status_code == 202
    assert notes(db_client, teacher)[0]["photos"][0]["photo_id"] == str(pid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE class_photos SET status='processing' WHERE id=:id"), dict(id=pid))
    status = box.call("photo_status")["data"]
    assert status["processing_count"] == 1 and str(pid) not in str(status)
    assert all(n["photos"] == [] for n in notes(db_client, teacher))
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE work_type='photo'"))


# LEFT_A: 같은 글이라도 요청 ID는 모두 보존하고, 바뀐 하나만 묶음에서 떼어요.
def duplicate_medication(client, parent, **fields):
    response = client.post(BASE + "/requests", headers=parent, json={
        "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "medication",
        "body": "[TEST] 같은 투약 부탁", "medication_name": "[TEST] 시럽", "medication_dose": "2mL",
        "medication_time": "점심 뒤", **fields})
    assert response.status_code == 202, response.text
    return response.json()["request"]["id"]


def medication_note(client, teacher):
    return next(n for n in notes(client, teacher) if n["child_id"] == str(seed.CHILD))


def medication_lines(note):
    return [line for line in note["content"]["items"] if line["key"] == "medication"]


@pytest.mark.parametrize("change", ["complete", "update", "cancel", "undo"])
def test_duplicate_care_changes_only_one_request(db_client, teacher, seeded_db, change):
    from agents.graphs.daily_note import source_request_ids
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    ids = [duplicate_medication(db_client, parent) for _ in range(3)]
    assert draft(db_client, teacher).status_code == 202
    before = medication_note(db_client, teacher)
    line, = medication_lines(before)
    assert set(source_request_ids(line["source"])) == set(ids)
    assert line["request_statuses"] == dict.fromkeys(ids, "received")
    rid = ids[1]  # 대표 ID가 아닌 것도 똑같이 바뀌어야 해요.
    if change in ("complete", "undo"):
        for decision in ("confirm", "complete"):
            response = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                                      json={"version": 1, "decision": decision})
            assert response.status_code == 200, response.text
    elif change == "update":
        response = db_client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                                   json={"version": 1, "medication_dose": "3mL"})
    else:
        response = db_client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
    assert response.status_code == 200, response.text
    if change == "undo":
        response = db_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                                  json={"version": 1, "decision": "undo", "reason_text": "[TEST] 잘못 누름"})
        assert response.status_code == 200, response.text
    after = medication_note(db_client, teacher)
    lines = medication_lines(after)
    assert len(lines) == (2 if change in ("complete", "update") else 1)
    covered = {i for line in lines for i in source_request_ids(line["source"])}
    assert covered == set(ids) - ({rid} if change == "cancel" else set())
    assert after["status"] == "needs_check" and after["confirmed_at"] is None
    assert any(c["request_id"] == rid for c in after["open_checks"]) == (change != "cancel")
    states = {rid: state for line in lines for rid, state in (line.get("request_statuses") or
              {line["source"]["request_id"]: line["request_status"]}).items()}
    expected = dict.fromkeys(ids, "received")
    if change == "cancel":
        expected.pop(rid)
    else:
        expected[rid] = {"complete": "completed", "update": "received", "undo": "assigned"}[change]
    assert states == expected
    # 요청 상태와 DB에 저장한 출처도 세 개 각각 그대로예요.
    with seeded_db.connect() as conn:
        saved = conn.scalar(text("SELECT content FROM daily_notes WHERE id=:id"), {"id": after["id"]})
        original = conn.scalar(text("SELECT ai_original FROM daily_notes WHERE id=:id"), {"id": after["id"]})
    assert {i for line in medication_lines({"content": saved}) for i in source_request_ids(line["source"])} == covered
    assert set(source_request_ids(medication_lines({"content": original})[0]["source"])) == set(ids)


def test_duplicate_care_late_request_regenerate_send_correct(db_client, teacher, seeded_db):
    from agents.graphs.daily_note import source_request_ids
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    ids = [duplicate_medication(db_client, parent) for _ in range(2)]
    response = draft(db_client, teacher)
    assert response.status_code == 202
    ids.append(duplicate_medication(db_client, parent))  # 초안 뒤에 온 요청도 같은 줄에 붙어요.
    current = medication_note(db_client, teacher)
    line, = medication_lines(current)
    assert set(source_request_ids(line["source"])) == set(ids)
    assert any(c["request_id"] == ids[-1] for c in current["open_checks"])
    again = db_client.post(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}/regenerate", headers=teacher)
    assert again.status_code == 202, again.text
    current = medication_note(db_client, teacher)
    assert set(source_request_ids(medication_lines(current)[0]["source"])) == set(ids)
    assert not any(c["kind"] == "request_missed" for c in current["open_checks"])
    for note in notes(db_client, teacher):
        patched = db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "content": note["content"], "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]})
        assert patched.status_code == 200, patched.text
    sent = db_client.post(BASE + "/daily-notes/send", headers=teacher, json=batch())
    assert sent.status_code == 200 and sent.json()["sent_count"] == 20, sent.text
    current = medication_note(db_client, teacher)
    corrected = db_client.post(f"{BASE}/daily-notes/{current['id']}/correct", headers=teacher,
        json={"version": current["version"], "content": current["content"], "reason_text": "[TEST] 정정 출처 보존"})
    assert corrected.status_code == 200, corrected.text
    for decision in ("confirm", "complete"):
        result = db_client.post(f"{BASE}/requests/{ids[-1]}/care-decisions", headers=teacher,
                                json={"version": 1, "decision": decision})
        assert result.status_code == 200, result.text
    final = medication_note(db_client, teacher)
    assert final["content"]["items"][0] == current["content"]["items"][0]
    line, = medication_lines(final)
    assert line["request_statuses"] == {ids[0]: "received", ids[1]: "received", ids[2]: "completed"}
    # 발송 감사도 대표 하나만 세지 않아요.
    with seeded_db.connect() as conn:
        detail = conn.scalar(text("SELECT detail FROM events WHERE daily_note_id=:id AND action='daily_note_sent'"),
                             {"id": final["id"]})
    assert detail["care_checked"] == 3 and detail["medication_mismatch"] == 0


def test_duplicate_care_keeps_empty_fields_different_text_and_other_child_apart(db_client, teacher, seeded_db):
    from agents.graphs.daily_note import source_request_ids
    parent = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    ids = [duplicate_medication(db_client, parent) for _ in range(2)]
    empty = [duplicate_medication(db_client, parent, medication_name=None) for _ in range(2)]
    different = duplicate_medication(db_client, parent, medication_dose="2ml")  # 뜻을 판단하지 않아요.
    with seeded_db.begin() as conn:
        other_child = conn.scalar(text("SELECT id FROM children WHERE classroom_id=:room AND id<>:child ORDER BY id LIMIT 1"),
                                  {"room": seed.CLASS_STAR, "child": seed.CHILD})
        conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:parent,'other')"),
                     {"org": seed.ORG, "child": other_child, "parent": seed.PARENT})
    other = duplicate_medication(db_client, parent, child_id=str(other_child))
    draft(db_client, teacher)
    current = medication_note(db_client, teacher)
    lines = medication_lines(current)
    assert len(lines) == 4
    assert set(source_request_ids(lines[0]["source"])) == set(ids)
    assert all(len(source_request_ids(line["source"])) == 1 for line in lines[1:])
    assert {rid for line in lines[1:] for rid in source_request_ids(line["source"])} == {*empty, different}
    other_note = next(n for n in notes(db_client, teacher) if n["child_id"] == str(other_child))
    assert source_request_ids(medication_lines(other_note)[0]["source"]) == [other]
    # 추가 출처에 다른 아이를 끼워도 PATCH의 범위 검사가 거절해요.
    current["content"]["items"].extend([dict(lines[0], source=dict(lines[0]["source"], request_ids=[*ids, other]))])
    rejected = db_client.patch(f"{BASE}/daily-notes/{current['id']}", headers=teacher, json={"content": current["content"]})
    assert rejected.status_code == 422, rejected.text
