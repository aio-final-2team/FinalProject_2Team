"""T46 팀 확인 전 초안: 보호자 요청부터 실제 확인·완료와 알림장까지 두 모드로 검사해요."""

from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import notes, notifications, request_actions, seed, store
from tests.integration.api.helpers import BASE, err


@pytest.fixture(autouse=True, params=["mock", "db"])
def care_backend(request, monkeypatch):
    if request.param == "db":
        from app.core import users
        from app.modules.daily_notes import notes as db_notes
        from app.modules.notifications import notifications as db_notifications
        from app.modules.requests import requests
        from tests.integration.db.test_daily_notes_runner import booked_lunch
        with request.getfixturevalue("seeded_db").begin() as conn:
            booked_lunch(conn, seed.MENU, store.now().date(), "카레라이스")
        modules = users, requests, db_notes, db_notifications
    else:
        modules = store, request_actions, notes, notifications
    for name, module in zip(("users", "request_actions", "notes", "notifications"), modules, strict=True):
        monkeypatch.setattr(backend, name, module)
    return request.param


def create(client, parent, kind="medication", **extra):
    payload = {"client_request_id": str(uuid4()), "type": kind, "child_id": str(seed.CHILD),
               "body": "[TEST] 보호자가 적은 원문 2mL\n점심 뒤 1회"}
    if kind == "medication":
        payload.update(medication_name="[TEST] 시럽", medication_dose="2mL", medication_time="점심 뒤")
    if kind == "pickup":
        payload["pickup_guardian_id"] = str(seed.PARENT)
    return client.post(BASE + "/requests", headers=parent, json={**payload, **extra})


def decide(client, actor, rid, decision="confirm", **extra):
    detail = client.get(f"{BASE}/requests/{rid}", headers=actor).json()
    version = (detail.get("care") or {}).get("version", 1)
    care = detail.get("care") or {}
    if decision in ("confirm", "complete") and (care.get("unregistered_pickup") or care.get("pickup_recheck")):
        extra.setdefault("pickup_check", "guardian_call" if decision == "confirm" else "id_checked")
    return client.post(f"{BASE}/requests/{rid}/care-decisions", headers=actor,
                       json={"decision": decision, "version": version, **extra})


def events(mode, rid):
    if mode == "mock":
        return [e.__dict__ for e in store.events_of(UUID(rid))]
    with transaction() as connection:
        return [dict(e) for e in connection.execute(text("SELECT * FROM events WHERE request_id=:id ORDER BY id"),
                                                   {"id": rid}).mappings()]


@pytest.mark.parametrize("kind,fields", [
    ("medication", {"medication_name": "[TEST] 시럽", "medication_dose": "2.5mL", "medication_time": "점심 뒤"}),
    ("pickup", {"pickup_guardian_id": None, "pickup_name": "[TEST] 할머니", "pickup_relation": "할머니"}),
    ("pickup", {"pickup_guardian_id": str(seed.PARENT)}),
])
def test_care_values_live_on_request_and_receipt_only_names_fields(client, parent, teacher, care_backend, kind, fields):
    key = str(uuid4())
    response = create(client, parent, kind, client_request_id=key, **fields)
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
    names = ("medication_name", "medication_dose", "medication_time") if kind == "medication" else (
        "pickup_guardian_id", "pickup_name", "pickup_relation", "pickup_time")
    expected = {name: detail[name] for name in names}
    assert all(detail[name] == value for name, value in fields.items())
    if kind == "pickup" and fields["pickup_guardian_id"]:
        assert detail["pickup_name"] and detail["pickup_relation"]
    if care_backend == "mock":
        stored = store.state().requests[UUID(rid)].care_detail
    else:
        with transaction() as connection:
            stored = connection.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})
    assert stored == {**expected, "care_date_source": None}  # 화면이 날을 안 골랐다는 표시(글에서 날을 읽어요)
    receipt = next(e for e in events(care_backend, rid) if e["action"] == "created" and e["to_status"] == "received")
    assert set(receipt["detail"]) == {"trace_id", "fields"}
    assert set(receipt["detail"]["fields"]) == set(expected)
    # 같은 접수 키의 재전송은 구조화 값·이력도 처음 것 그대로 둔다.
    repeated = create(client, parent, kind, client_request_id=key, **fields)
    assert repeated.status_code == 200 and repeated.json()["request"]["id"] == rid
    assert len(events(care_backend, rid)) == 1
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"] == detail


@pytest.mark.parametrize("kind,medication_time", [("medication", "11:30"), ("medication", None), ("pickup", None)])
def test_care_list_medication_time_matches_detail(client, parent, teacher, director, kind, medication_time):
    created = create(client, parent, kind, medication_time=medication_time)
    assert created.status_code == 202, created.text
    rid = created.json()["request"]["id"]
    values = [medication_time, "14:00", None] if kind == "medication" else [None]
    for index, value in enumerate(values):
        if index:
            detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
            updated = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                                   json={"version": detail["version"], "medication_time": value})
            assert updated.status_code == 200, updated.text
        detail = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"]
        for actor in (teacher, director):
            response = client.get(BASE + "/care-requests?size=100", headers=actor)
            assert response.status_code == 200, response.text
            item = next(r for r in response.json()["items"] if r["id"] == rid)
            assert item["medication_time"] == detail["medication_time"] == value
            if kind == "medication":
                assert item["sort_minute"] == {"11:30": 690, "14:00": 840, None: None}[value]


def test_care_list_includes_current_child_identity(client, parent, teacher, director, care_backend):
    rid = create(client, parent).json()["request"]["id"]
    if care_backend == "mock":
        store.state().children[seed.CHILD].display_name = "[TEST] 바뀐 아이 이름"
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE children SET display_name='[TEST] 바뀐 아이 이름' WHERE id=:id"),
                               {"id": seed.CHILD})
    for actor in (teacher, director):
        result = client.get(BASE + "/care-requests?size=100", headers=actor)
        assert result.status_code == 200, result.text
        item = next(r for r in result.json()["items"] if r["id"] == rid)
        assert item["child_id"] == str(seed.CHILD) and item["child_name"] == "[TEST] 바뀐 아이 이름"


@pytest.mark.parametrize("kind", ["medication", "pickup"])
def test_care_requires_human_confirm_then_complete_and_keeps_original(client, parent, teacher, care_backend, kind):
    response = create(client, parent, kind, client_request_id="care-once-1234")
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    assert create(client, parent, kind, client_request_id="care-once-1234").json()["request"]["id"] == rid
    initial = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert initial["request"]["status"] == "received" and initial["care"]["confirmed_at"] is None
    assert initial["messages"][0]["body"] == "[TEST] 보호자가 적은 원문 2mL\n점심 뒤 1회"
    assert len(initial["messages"]) == 1 and initial["sources"] == []
    stream = client.get(f"{BASE}/requests/{rid}/stream", headers=parent)
    assert "event: done" in stream.text and "event: stage" not in stream.text
    err(decide(client, teacher, rid, "complete", **pickup), 409, "INVALID_TRANSITION")
    err(decide(client, parent, rid, **pickup), 403, "FORBIDDEN_ROLE")
    confirmed = decide(client, teacher, rid, **pickup)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["request"]["status"] == "assigned"
    assert confirmed.json()["care"]["confirmed_at"].endswith("+09:00")
    assert confirmed.json()["care"]["completed_at"] is None
    assert decide(client, teacher, rid, **pickup).json() == confirmed.json()
    complete = decide(client, teacher, rid, "complete", **pickup)
    assert complete.status_code == 200, complete.text
    assert complete.json()["request"]["status"] == "completed"
    assert complete.json()["care"]["completed_at"].endswith("+09:00")
    assert decide(client, teacher, rid, "complete", **pickup).json() == complete.json()
    err(decide(client, teacher, rid, **pickup), 409, "INVALID_TRANSITION")
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["care"] == complete.json()["care"] and detail["messages"] == initial["messages"]
    audit = [e for e in events(care_backend, rid) if e["action"] != "permission_denied"]
    assert [e["action"] for e in audit] == ["created", "checked", "completed"]
    assert [(e["from_status"], e["to_status"]) for e in audit] == [
        (None, "received"), ("received", "assigned"), ("assigned", "completed")]
    assert all(e["actor_type"] == "user" and e["card_id"] is None for e in audit)
    # 완료 알림은 동일 요청당 한 번, 학부모에게 교직원 신원·보호자 원문을 더 싣지 않아요.
    items = client.get(BASE + "/notifications?size=100", headers=parent).json()["items"]
    own = [n for n in items if n["request_id"] == rid]
    assert [n["kind"] for n in own] == ["completed", "care_confirmed"]
    assert all("2mL" not in (n["body"] or "") for n in own)
    if care_backend == "mock":
        assert not store.cards_of(UUID(rid))
        requested = [n for n in store.state().notifications.values() if n.request_id == UUID(rid)]
    else:
        with transaction() as connection:
            assert connection.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), {"id": rid}) == 0
            requested = [dict(n) for n in connection.execute(text("SELECT * FROM notifications WHERE request_id=:id"),
                                                            {"id": rid}).mappings()]
    requested = [n if isinstance(n, dict) else n.__dict__ for n in requested]
    assert len(requested) == 3 and len({n["dedupe_key"] for n in requested}) == 3
    staff_notice = next(n for n in requested if n["kind"] == "care_requested")
    assert str(staff_notice["recipient_id"]) == str(seed.TEACHER)


@pytest.mark.parametrize("kind,guardian", [("pickup", str(seed.PARENT_OTHER)),
                                           ("pickup", str(seed.TEACHER)), ("medication", str(seed.PARENT))])
def test_explicit_guardian_id_must_belong_to_child_and_only_for_pickup(client, parent, kind, guardian):
    err(create(client, parent, kind, pickup_guardian_id=guardian), 422, "VALIDATION_FAILED")


def test_pickup_rechecks_current_registration_and_matching_identity(client, parent, teacher, care_backend):
    rid = create(client, parent, "pickup").json()["request"]["id"]
    for guardian in (None, seed.PARENT_OTHER):
        err(decide(client, teacher, rid, pickup_guardian_id=str(guardian) if guardian else None), 422, "VALIDATION_FAILED")
    assert decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT)).status_code == 200
    # 확인 뒤 연결이 바뀌어도 당시 인계자는 보존하되 직접 확인 방법을 다시 남겨요.
    if care_backend == "mock":
        store.state().children[seed.CHILD].guardian_ids = []
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM child_guardians WHERE child_id=:child AND user_id=:user"),
                               {"child": seed.CHILD, "user": seed.PARENT})
    completed = decide(client, teacher, rid, "complete", pickup_guardian_id=str(seed.PARENT))
    assert completed.status_code == 200, completed.text
    assert completed.json()["request"]["status"] == "completed"


def test_care_scope_staff_queue_and_guardian_list(client, parent, parent_other, teacher, teacher_other, director):
    rid = create(client, parent).json()["request"]["id"]
    path = f"{BASE}/children/{seed.CHILD}/pickup-guardians"
    for actor in (parent, teacher, director):
        result = client.get(path, headers=actor)
        assert result.status_code == 200, result.text
        assert [g["id"] for g in result.json()["items"]] == [str(seed.PARENT)]
        assert set(result.json()["items"][0]) == {"id", "display_name", "relation"}
        assert result.json()["items"][0]["relation"] == "other"
    for actor in (parent_other, teacher_other):
        err(client.get(path, headers=actor), 404, "NOT_FOUND")
        err(client.get(f"{BASE}/requests/{rid}", headers=actor), 404, "NOT_FOUND")
    err(decide(client, teacher_other, rid), 404, "NOT_FOUND")
    err(client.get(BASE + "/care-requests", headers=parent), 403, "FORBIDDEN_ROLE")
    for actor in (teacher, director):
        result = client.get(BASE + "/care-requests", headers=actor, params={"classroom_id": str(seed.CLASS_STAR)})
        assert result.status_code == 200, result.text
        assert rid in {r["id"] for r in result.json()["items"]}
        assert all(r["type"] in ("medication", "pickup") for r in result.json()["items"])
        assert client.get(BASE + "/care-requests", headers=actor, params={"page": 10**30}).json()["items"] == []
    err(client.get(BASE + "/care-requests", headers=teacher_other,
                   params={"classroom_id": str(seed.CLASS_STAR)}), 404, "NOT_FOUND")
    own = client.get(BASE + "/requests", headers=parent).json()
    assert rid in {r["id"] for r in own["items"]}
    assert decide(client, director, rid).status_code == 200
    assigned = client.get(BASE + "/care-requests?status=assigned", headers=teacher).json()
    assert assigned["total"] == 1 and assigned["items"][0]["next_action"] == "complete"


@pytest.mark.parametrize("kind", ["medication", "pickup"])
def test_note_lines_show_current_care_state_and_sync_completion(client, parent, teacher, care_backend, kind):
    from tests.integration.api.test_note_v05 import saved_content

    rid = create(client, parent, kind).json()["request"]["id"]
    day = store.now().date().isoformat()
    draft = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": day, "activities": "[TEST] 놀이", "supplies": "수건"})
    assert draft.status_code == 202, draft.text
    def note_line():
        result = client.get(BASE + "/daily-notes", headers=teacher,
                            params={"date": day, "classroom_id": str(seed.CLASS_STAR)})
        assert result.status_code == 200, result.text
        note = next(n for n in result.json()["items"] if n["child_id"] == str(seed.CHILD))
        return note, next(line for line in note["content"]["items"] if line["source"]["request_id"] == rid)
    original, line = note_line()
    assert line["key"] == kind and line["request_status"] == "received"
    expected = ("[TEST] 시럽 2mL, 점심 뒤 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)" if kind == "medication" else
                "하늘이 보호자 인계 요청이 있었어요")
    assert line["value"] == expected
    before = line["value"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    for action, expected in (("confirm", "assigned"), ("complete", "completed")):
        response = decide(client, teacher, rid, action, **pickup)
        assert response.status_code == 200, response.text
        current, line = note_line()
        assert line["request_status"] == expected
        value = before + " — " + response.json()["care"]["result_line"] if kind == "pickup" and action == "complete" else before
        if kind == "medication" and action == "complete":
            value = "[TEST] 시럽 2mL, 점심 뒤 — 투약 완료 처리했어요"
        assert line["value"] == value
    # 알림장 확인·발송은 요청의 실제 완료를 대신하지 않아요. 읽기용 상태를 저장하지 않아요.
    result = client.patch(f"{BASE}/daily-notes/{original['id']}", headers=teacher,
                          json={"content": current["content"]})
    assert result.status_code == 200, result.text
    if care_backend == "mock":
        note = store.state().notes[UUID(original["id"])]
        assert all("request_status" not in i for i in note.content["items"])
        assert saved_content(note.ai_original) == saved_content(original["content"])
        assert saved_content(note.content) == saved_content(current["content"])
    else:
        with transaction() as connection:
            row = connection.execute(text("SELECT content,ai_original FROM daily_notes WHERE id=:id"),
                                     {"id": original["id"]}).mappings().one()
            assert all("request_status" not in i for i in row["content"]["items"])
            assert saved_content(row["ai_original"]) == saved_content(original["content"])
            assert saved_content(row["content"]) == saved_content(current["content"])


def test_non_care_rejected_but_seed_grandmother_pickup_can_be_confirmed(client, teacher):
    err(decide(client, teacher, str(seed.REQUEST_COUGH)), 409, "INVALID_TRANSITION")
    before = client.get(f"{BASE}/requests/{seed.REQUEST_PICKUP}", headers=teacher).json()
    assert before["messages"][0]["body"] == "오늘 할머니가 데리러 가요"
    assert before["care"]["unregistered_pickup"] is True
    result = decide(client, teacher, str(seed.REQUEST_PICKUP))
    assert result.status_code == 200, result.text
    assert result.json()["care"]["confirmed_at"] is not None


def test_inactive_registered_guardian_is_hidden_and_rejected(client, parent, care_backend):
    if care_backend == "mock":
        child = store.state().children[seed.CHILD]
        child.guardian_ids = [*child.guardian_ids, seed.PARENT_OTHER]
        store.state().users[seed.PARENT_OTHER].is_active = False
    else:
        with transaction() as connection:
            connection.execute(text("""
                INSERT INTO child_guardians (org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'other')
            """), {"org": seed.ORG, "child": seed.CHILD, "user": seed.PARENT_OTHER})
            connection.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": seed.PARENT_OTHER})
    rows = client.get(f"{BASE}/children/{seed.CHILD}/pickup-guardians", headers=parent).json()["items"]
    assert [r["id"] for r in rows] == [str(seed.PARENT)]
    err(create(client, parent, "pickup", pickup_guardian_id=str(seed.PARENT_OTHER)), 422, "VALIDATION_FAILED")


def test_expired_teacher_assignment_cannot_list_or_confirm_care(client, parent, teacher, care_backend):
    from datetime import timedelta

    rid = create(client, parent).json()["request"]["id"]
    yesterday = store.now().date() - timedelta(days=1)
    if care_backend == "mock":
        store.state().classroom_staff[0].valid_to = yesterday
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE classroom_staff SET valid_to=:until WHERE user_id=:user"),
                               {"until": yesterday, "user": seed.TEACHER})
    assert client.get(BASE + "/care-requests", headers=teacher).json()["items"] == []
    err(decide(client, teacher, rid), 404, "NOT_FOUND")


def test_note_care_line_requires_matching_request_type_and_source(client, parent, teacher):
    rid = create(client, parent).json()["request"]["id"]
    day = store.now().date().isoformat()
    draft = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": day, "activities": "[TEST] 놀이", "supplies": "수건"})
    assert draft.status_code == 202, draft.text
    note = next(n for n in client.get(BASE + "/daily-notes", headers=teacher,
                                    params={"date": day, "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
                if n["child_id"] == str(seed.CHILD))
    for source in ({"type": "teacher_input"}, {"type": "request", "request_id": rid}):
        line = {"key": "pickup", "label": "[TEST] 귀가", "value": "[TEST] 잘못된 출처", "source": source}
        err(client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher,
                         json={"content": {"items": [line]}}), 422, "VALIDATION_FAILED")


def notices(mode, rid):
    if mode == "mock":
        return [n.__dict__ for n in store.state().notifications.values() if str(n.request_id) == str(rid)]
    with transaction() as connection:
        return [dict(n) for n in connection.execute(text("SELECT * FROM notifications WHERE request_id=:id ORDER BY id"),
                                                   {"id": rid}).mappings()]


def test_notice_names_the_day_when_a_past_request_is_finished_today(client, parent, teacher, care_backend):
    """6일 전 하원을 오늘 마치면 보호자 알림에 그날 날짜가 적혀요. 오늘 것은 전과 같아요."""
    past = store.now().date() - timedelta(days=6)
    for day, bodies in ((None, ["선생님 확인 완료", "인계 완료"]),
                        (past, [f"{past.month}월 {past.day}일 요청 · {label}" for label in ("선생님 확인 완료", "인계 완료")])):
        rid = create(client, parent, "pickup").json()["request"]["id"]
        if day and care_backend == "mock":
            store.state().requests[UUID(rid)].care_date = day
        elif day:
            with transaction() as connection:
                connection.execute(text("UPDATE requests SET care_date=:day WHERE id=:id"), {"day": day, "id": rid})
        for step in ("confirm", "complete"):
            assert decide(client, teacher, rid, step, pickup_guardian_id=str(seed.PARENT)).status_code == 200
        assert [n["body"] for n in notices(care_backend, rid) if n["kind"] in ("care_confirmed", "completed")] == bodies


def test_unregistered_pickup_is_marked_and_director_notified_once(client, parent, teacher, care_backend):
    result = create(client, parent, "pickup", pickup_guardian_id=None, pickup_name="[TEST] 할머니",
                    pickup_relation="할머니")
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    assert detail["care"]["pickup_name"] == "[TEST] 할머니"
    assert detail["care"]["pickup_relation"] == "할머니"
    assert detail["care"]["unregistered_pickup"] is True
    queue = client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"]
    item = next(r for r in queue if r["id"] == rid)
    assert item["unregistered_pickup"] and item["version"] == 1 and item["next_action"] == "confirm"
    for _ in range(2):
        assert decide(client, teacher, rid).status_code == 200
    warnings = [e for e in events(care_backend, rid) if e["detail"].get("unregistered_pickup")]
    assert len(warnings) == 1 and warnings[0]["detail"]["label"] == "미등록 인계자 확인"
    assert str(warnings[0]["actor_id"]) == str(seed.TEACHER)
    director_notices = [n for n in notices(care_backend, rid) if str(n["recipient_id"]) == str(seed.DIRECTOR)]
    assert len(director_notices) == 1 and director_notices[0]["body"] == "미등록 인계자 확인 · 보호자 전화 확인"
    assert decide(client, teacher, rid, "complete").status_code == 200


@pytest.mark.parametrize("identity", [{}, {"pickup_name": "[TEST] 김영희", "pickup_relation": "할머니"}])
def test_unregistered_pickup_reconfirmation_keeps_one_director_notice(client, parent, teacher, care_backend, identity):
    rid = create(client, parent, "pickup", pickup_guardian_id=None, **identity).json()["request"]["id"]
    for version in range(1, 4):
        confirmed = decide(client, teacher, rid)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["care"]["version"] == version
        assert decide(client, teacher, rid).json() == confirmed.json()
        if version < 3:
            correction = client.post(f"{BASE}/requests/{rid}/messages", headers=parent,
                                     json={"body": "[TEST] 귀가 시간만 정정해요. 인계자는 같아요."})
            assert correction.status_code == 201, correction.text
    warnings = [e for e in events(care_backend, rid) if e["detail"].get("unregistered_pickup")]
    assert [e["detail"]["version"] for e in warnings] == [1, 2, 3]
    rows = notices(care_backend, rid)
    director_notices = [n for n in rows if str(n["recipient_id"]) == str(seed.DIRECTOR)]
    assert len(director_notices) == 1 and director_notices[0]["body"] == "미등록 인계자 확인 · 보호자 전화 확인"
    assert len([n for n in rows if n["kind"] == "care_confirmed"]) == 3
    assert len([n for n in rows if n["body"] == "보호자가 내용을 추가했어요. 다시 확인해 주세요."]) == 2


@pytest.mark.parametrize("changed", [{"pickup_name": "[TEST] 이영희"}, {"pickup_relation": "이모"}])
def test_unregistered_pickup_notice_distinguishes_identity_and_request(client, parent, teacher, care_backend, changed):
    identity = {"pickup_guardian_id": None, "pickup_name": "[TEST] 김영희", "pickup_relation": "할머니"}
    rid = create(client, parent, "pickup", **identity).json()["request"]["id"]
    assert decide(client, teacher, rid).status_code == 200
    # 확인 이력→알림 경계에서 동일 신원의 중복 경고 키를 검사해요.
    for snapshot in ({**identity, **changed}, {**identity, **changed}, identity):
        detail = {"unregistered_pickup": True, "pickup_snapshot": snapshot}
        if care_backend == "mock":
            with store._lock:
                store.add_event(store.state().requests[UUID(rid)], "checked", **detail)
        else:
            from app.modules.requests.events import record
            with transaction() as connection:
                req = connection.execute(text("SELECT * FROM requests WHERE id=:id FOR NO KEY UPDATE"),
                                         {"id": rid}).mappings().one()
                record(connection, req, "checked", **detail)
    director_notices = [n for n in notices(care_backend, rid) if str(n["recipient_id"]) == str(seed.DIRECTOR)]
    assert len(director_notices) == 2
    assert sorted(n["body"] for n in director_notices) == sorted(["미등록 인계자 확인 · 보호자 전화 확인", "미등록 인계자 확인"])
    other = create(client, parent, "pickup", **identity).json()["request"]["id"]
    assert decide(client, teacher, other).status_code == 200
    other_notices = [n for n in notices(care_backend, other) if str(n["recipient_id"]) == str(seed.DIRECTOR)]
    assert len(other_notices) == 1
    assert other_notices[0]["dedupe_key"] not in {n["dedupe_key"] for n in director_notices}


@pytest.mark.parametrize("fields,missing", [({}, ["medication_name", "medication_dose", "medication_time"]),
    ({"medication_name": "[TEST] 약", "medication_dose": "  "}, ["medication_dose", "medication_time"]),
    ({"medication_name": "[TEST] 약", "medication_dose": "2.5mL", "medication_time": "점심 뒤"}, [])])
def test_medication_missing_values_are_shown_without_guessing(client, parent, teacher, fields, missing):
    result = create(client, parent, **{k: fields.get(k) for k in ("medication_name", "medication_dose", "medication_time")})
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    detail = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    assert detail["request"]["missing_fields"] == detail["care"]["missing_fields"] == missing
    assert detail["care"]["medication_time"] == fields.get("medication_time")
    item = next(r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert item["missing_fields"] == missing
    assert decide(client, teacher, rid).status_code == 200


@pytest.mark.parametrize("kind", ["medication", "pickup"])
def test_parent_correction_clears_confirmation_and_rejects_seen_old_version(client, parent, teacher, care_backend, kind):
    rid = create(client, parent, kind).json()["request"]["id"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    confirmed = decide(client, teacher, rid, **pickup)
    assert confirmed.status_code == 200, confirmed.text
    count = len(notices(care_backend, rid))
    posted = client.post(f"{BASE}/requests/{rid}/messages", headers=parent,
                         json={"body": "[TEST] 정정: 5mL 말고 2.5mL예요. 취소할게요."})
    assert posted.status_code == 201, posted.text
    changed = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    assert changed["request"]["status"] == "received"
    assert changed["care"]["confirmed_at"] is None and changed["care"]["version"] == 2
    assert len(changed["messages"]) == 2
    added = [e for e in events(care_backend, rid) if e["action"] == "message_added"]
    assert len(added) == 1 and added[0]["detail"]["care_message"]
    item = next(r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert item["version"] == 2 and item["next_action"] == "confirm"
    updated = notices(care_backend, rid)
    assert len(updated) == count + 1
    notice = next(n for n in updated if n["body"] == "보호자가 내용을 추가했어요. 다시 확인해 주세요.")
    assert str(notice["recipient_id"]) == str(seed.TEACHER)
    for action in ("confirm", "complete"):
        err(decide(client, teacher, rid, action, version=1, **pickup), 409, "CARD_VERSION_CONFLICT")
    assert decide(client, teacher, rid, **pickup).status_code == 200
    assert decide(client, teacher, rid, "complete", **pickup).status_code == 200


def test_received_message_also_changes_version_and_decisions_require_it(client, parent, teacher):
    rid = create(client, parent).json()["request"]["id"]
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 취소"}).status_code == 201
    err(decide(client, teacher, rid, version=1), 409, "CARD_VERSION_CONFLICT")
    err(client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher, json={"decision": "confirm"}),
        422, "VALIDATION_FAILED")


@pytest.mark.parametrize("change", ["inactive", "unlinked"])
def test_completion_uses_confirmed_pickup_snapshot(client, parent, teacher, care_backend, change):
    rid = create(client, parent, "pickup").json()["request"]["id"]
    confirmed = decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT))
    assert confirmed.status_code == 200
    snapshot = confirmed.json()["care"]
    if care_backend == "mock":
        if change == "inactive":
            store.state().users[seed.PARENT].is_active = False
        else:
            store.state().children[seed.CHILD].guardian_ids = []
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE users SET is_active=false WHERE id=:user") if change == "inactive" else text(
                "DELETE FROM child_guardians WHERE user_id=:user AND child_id=:child"),
                {"user": seed.PARENT, "child": seed.CHILD})
    result = decide(client, teacher, rid, "complete", pickup_guardian_id=str(seed.PARENT))
    assert result.status_code == 200, result.text
    assert result.json()["care"]["pickup_name"] == snapshot["pickup_name"]
    assert result.json()["care"]["confirmed_at"] == snapshot["confirmed_at"]


def test_pickup_change_is_immediate_after_hours(client, parent, teacher, care_backend, monkeypatch):
    from datetime import datetime
    from app.core.schedule import KST

    evening = datetime(2026, 11, 20, 19, 15, tzinfo=KST)
    if care_backend == "mock":
        monkeypatch.setattr(store, "now", lambda: evening)
    rid = create(client, parent, "pickup").json()["request"]["id"]
    assert decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT)).status_code == 200
    assert client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 귀가 변경"}).status_code == 201
    row = next(n for n in notices(care_backend, rid) if n["body"] == "보호자가 내용을 추가했어요. 다시 확인해 주세요.")
    assert row["deliver_after"] == row["created_at"]


@pytest.mark.parametrize("sort", ["created_at", "-created_at", "updated_at", "-updated_at"])
def test_care_list_sort_is_shared_with_other_lists(client, parent, teacher, sort):
    ids = [create(client, parent).json()["request"]["id"] for _ in range(3)]
    assert client.post(f"{BASE}/requests/{ids[0]}/messages", headers=parent, json={"body": "[TEST] 변경"}).status_code == 201
    result = client.get(BASE + "/care-requests?size=100", headers=teacher, params={"sort": sort})
    assert result.status_code == 200, result.text
    ordered = [r["id"] for r in result.json()["items"] if r["id"] in ids]
    # 접수 시각은 메시지가 붙어도 그대로예요. 화면이 '그날 접수된 요청'을 셀 때 써요.
    mine = {r["id"]: r for r in result.json()["items"] if r["id"] in ids}
    assert all(r["created_at"] <= r["updated_at"] for r in mine.values())
    assert mine[ids[0]]["created_at"] < mine[ids[0]]["updated_at"]
    expected = [ids[1], ids[2], ids[0]] if sort.lstrip("-") == "updated_at" else ids
    assert ordered == (list(reversed(expected)) if sort.startswith("-") else expected)


def test_concurrent_confirm_and_cancellation_never_confirm_after_cancel_20_rounds(client, parent, teacher, care_backend):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi.testclient import TestClient
    from app.main import app

    with ThreadPoolExecutor(max_workers=2) as pool:
        for _ in range(20):
            rid = create(client, parent).json()["request"]["id"]
            gate = Barrier(2)
            def send(cancel):
                with TestClient(app) as concurrent_client:
                    gate.wait(timeout=5)
                    if cancel:
                        return concurrent_client.post(f"{BASE}/requests/{rid}/messages", headers=parent,
                                                      json={"body": "[TEST] 취소할게요"})
                    return concurrent_client.post(f"{BASE}/requests/{rid}/care-decisions", headers=teacher,
                                                  json={"decision": "confirm", "version": 1})
            confirmation, cancellation = pool.submit(send, False), pool.submit(send, True)
            checked, cancelled = confirmation.result(timeout=10), cancellation.result(timeout=10)
            assert checked.status_code in (200, 409), checked.text
            assert cancelled.status_code == 201, cancelled.text
            if checked.status_code == 409:
                assert checked.json()["error"]["code"] == "CARD_VERSION_CONFLICT"
            audit = events(care_backend, rid)
            cancel_id = next(e["id"] for e in audit if e["detail"].get("care_message"))
            assert all(e["id"] < cancel_id for e in audit if e["detail"].get("care_decision") == "confirm")
            final = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
            assert final["request"]["status"] == "received" and final["care"]["confirmed_at"] is None
            assert final["care"]["version"] == 2


@pytest.mark.parametrize("kind", ["medication", "pickup"])
@pytest.mark.parametrize("confirmed", [False, True])
def test_staff_care_reject_requires_reason_and_notifies_parent(client, parent, teacher, care_backend, kind, confirmed):
    rid = create(client, parent, kind).json()["request"]["id"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    if confirmed:
        assert decide(client, teacher, rid, **pickup).status_code == 200
    for reason in (None, "", "   "):
        err(decide(client, teacher, rid, "reject", reason_text=reason), 422, "VALIDATION_FAILED")
    rejected = decide(client, teacher, rid, "reject", reason_text="  [TEST] 약을 다시 확인해 주세요  ")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["request"]["status"] == "rejected"
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["resolution"] == "rejected"
    assert detail["rejection"] == {"reason_code": "other", "reason_text": "[TEST] 약을 다시 확인해 주세요"}
    assert detail["request"]["status_label"] == ("투약하지 않음" if kind == "medication" else "처리할 수 없는 요청이에요")
    event = next(e for e in events(care_backend, rid) if e["detail"].get("care_decision") == "reject")
    assert event["action"] == "dismissed" and str(event["actor_id"]) == str(seed.TEACHER)
    notice = next(n for n in notices(care_backend, rid) if n["kind"] == "care_rejected")
    assert str(notice["recipient_id"]) == str(seed.PARENT)
    assert notice["body"] == detail["rejection"]["reason_text"]
    visible = client.get(BASE + "/notifications?size=100", headers=parent)
    assert visible.status_code == 200, visible.text
    assert any(n["kind"] == "care_rejected" for n in visible.json()["items"])
    for decision in ("confirm", "complete", "reject"):
        err(decide(client, teacher, rid, decision, reason_text="[TEST] 다시", **pickup), 409, "INVALID_TRANSITION")
    err(client.post(f"{BASE}/requests/{rid}/cancel", headers=parent), 409, "INVALID_TRANSITION")


@pytest.mark.parametrize("kind", ["medication", "pickup"])
@pytest.mark.parametrize("confirmed", [False, True])
def test_parent_care_cancel_is_explicit_terminal_and_has_own_label(client, parent, teacher, care_backend, kind, confirmed):
    rid = create(client, parent, kind).json()["request"]["id"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    if confirmed:
        assert decide(client, teacher, rid, **pickup).status_code == 200
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    cancelled = client.post(f"{BASE}/requests/{rid}/cancel", headers=parent)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["request"]["status"] == "rejected"
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["status_label"] == detail["timeline"][-1]["label"] == "취소함"
    assert detail["rejection"] is None and detail["messages"] == before["messages"]
    assert detail["care"] == before["care"]
    parent_item = next(r for r in client.get(BASE + "/requests?status=rejected&size=100", headers=parent).json()["items"] if r["id"] == rid)
    staff_item = next(r for r in client.get(BASE + "/care-requests?status=rejected&size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert parent_item["resolution"] == staff_item["resolution"] == detail["request"]["resolution"] == "cancelled"
    assert parent_item["status_label"] == staff_item["status_label"] == "취소함"
    assert parent_item["next_action"] is staff_item["next_action"] is None
    event = next(e for e in events(care_backend, rid) if e["action"] == "cancelled")
    assert event["detail"]["cancelled_by_parent"] and str(event["actor_id"]) == str(seed.PARENT)
    notice = next(n for n in notices(care_backend, rid) if n["kind"] == "cancelled")
    assert str(notice["recipient_id"]) == str(seed.TEACHER)
    count = len(events(care_backend, rid))
    err(client.post(f"{BASE}/requests/{rid}/cancel", headers=parent), 409, "INVALID_TRANSITION")
    for decision in ("confirm", "complete"):
        err(decide(client, teacher, rid, decision, **pickup), 409, "INVALID_TRANSITION")
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_name": "[TEST] 약"}),
        409, "INVALID_TRANSITION")
    err(client.post(f"{BASE}/requests/{rid}/messages", headers=parent, json={"body": "[TEST] 뒤늦은 글"}),
        409, "INVALID_TRANSITION")
    assert len(events(care_backend, rid)) == count


@pytest.mark.parametrize("confirmed", [False, True])
def test_parent_medication_patch_updates_values_missing_fields_and_invalidates_old_decisions(client, parent, teacher, care_backend, confirmed):
    rid = create(client, parent, medication_name="[TEST] 원래 약").json()["request"]["id"]
    if confirmed:
        assert decide(client, teacher, rid).status_code == 200
    original = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    changed = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                           json={"version": 1, "medication_dose": "[TEST] 2mL", "medication_time": "[TEST] 점심 뒤"})
    assert changed.status_code == 200, changed.text
    care = changed.json()["care"]
    assert care["version"] == 2 and care["confirmed_at"] is None and care["completed_at"] is None
    assert care["medication_name"] == "[TEST] 원래 약" and care["missing_fields"] == []
    assert care["medication_dose"] == "[TEST] 2mL" and care["medication_time"] == "[TEST] 점심 뒤"
    assert changed.json()["request"]["status"] == "received"
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["missing_fields"] == [] and detail["messages"] == original["messages"]
    row = next(r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert row["missing_fields"] == [] and row["version"] == 2 and row["next_action"] == "confirm"
    # 요청 목록과 알림이 쓰는 제목도 고친 값이다. 보호자가 보낸 글은 위에서 그대로인지 봤다.
    title = "[TEST] 원래 약 · [TEST] 2mL · [TEST] 점심 뒤"
    assert detail["request"]["title"] == row["title"] == title
    assert decide(client, teacher, rid, version=2).status_code == 200
    told = [n for n in client.get(BASE + "/notifications?size=100", headers=parent).json()["items"] if n["request_id"] == rid]
    assert told and {n["request_title"] for n in told} == {title}
    if care_backend == "mock":
        stored = store.state().requests[UUID(rid)]
        assert stored.care_detail["medication_dose"] == "[TEST] 2mL" and stored.missing_fields == []
    else:
        with transaction() as connection:
            stored = connection.execute(text("SELECT care_detail,missing_fields FROM requests WHERE id=:id"), {"id": rid}).mappings().one()
            assert stored["care_detail"]["medication_dose"] == "[TEST] 2mL" and stored["missing_fields"] == []
    update = next(e for e in events(care_backend, rid) if e["action"] == "care_updated")
    assert set(update["detail"]["fields"]) == {"medication_dose", "medication_time"}
    assert set(update["detail"]) == {"trace_id", "fields", "version"}
    assert str(update["actor_id"]) == str(seed.PARENT) and update["detail"]["version"] == 2
    for decision in ("confirm", "complete", "reject"):
        err(decide(client, teacher, rid, decision, version=1, reason_text="[TEST] 옛 판"), 409, "CARD_VERSION_CONFLICT")
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_name": "[TEST] 옛 판"}),
        409, "CARD_VERSION_CONFLICT")
    assert decide(client, teacher, rid).status_code == 200
    cleared = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                           json={"version": 2, "medication_dose": None, "medication_time": "  "})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["care"]["missing_fields"] == ["medication_dose", "medication_time"]
    assert cleared.json()["care"]["medication_name"] == "[TEST] 원래 약"
    assert len([n for n in notices(care_backend, rid) if n["body"] == "보호자가 입력을 수정했어요. 다시 확인해 주세요."]) == 2


def test_parent_moves_the_day_and_the_teacher_checks_again(client, parent, teacher, care_backend):
    """보낸 뒤에도 할 날을 고쳐요. 지난 날·너무 먼 날·같은 부탁이 이미 있는 날은 받지 않아요."""
    today = datetime.now(KST).date()
    days = [str(today + timedelta(days=n)) for n in range(4)]
    rid = create(client, parent, care_dates=days[:2]).json()["request"]["id"]
    assert decide(client, teacher, rid).status_code == 200
    url = f"{BASE}/requests/{rid}/care"
    for bad in (str(today - timedelta(days=1)), str(today + timedelta(days=32)), days[1], None):
        err(client.patch(url, headers=parent, json={"version": 1, "care_date": bad}), 422, "VALIDATION_FAILED")
    moved = client.patch(url, headers=parent, json={"version": 1, "care_date": days[3]})
    assert moved.status_code == 200, moved.text
    care = moved.json()["care"]
    assert care["care_date"] == days[3] and care["version"] == 2 and care["confirmed_at"] is None
    assert moved.json()["request"]["status"] == "received"
    row = next(r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert row["care_date"] == days[3] and row["changed_fields"] == ["care_date"]


def test_two_medicines_make_two_requests_for_each_day(client, parent, teacher, care_backend):
    """약이 둘이면 약마다, 여러 날이면 날마다 하나예요. 모의 서버와 실제 서버가 같아요."""
    days = [str(datetime.now(KST).date() + timedelta(days=n)) for n in range(2)]
    meds = [dict(medication_name="[TEST] 시럽", medication_dose="3ml", medication_time="14:00"), dict(medication_name="[TEST] 가루약")]
    sent = client.post(BASE + "/requests", headers=parent, json={"client_request_id": f"meds-{uuid4()}", "type": "medication",
                       "body": "[TEST] 시럽 3ml랑 가루약 먹여 주세요", "child_id": str(seed.CHILD), "medications": meds, "care_dates": days})
    assert sent.status_code == 202, sent.text
    rid = sent.json()["request"]["id"]
    linked = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["linked"]
    assert sorted((x["why"], x["care_date"]) for x in linked) == [("day", days[1]), ("med", days[0])]
    items = {r["id"]: r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"]}
    other = items[next(x["id"] for x in linked if x["why"] == "med")]
    assert (other["medication_name"], other["medication_dose"], other["title"]) == ("[TEST] 가루약", None, "[TEST] 가루약")
    assert other["care_checks"] == items[rid]["care_checks"] == ["one_of_meds"]  # 글에 둘 다 적혀 있어 두 번 먹이지 않게 알려요


def test_pickup_patch_refreshes_snapshot_and_warns_for_changed_unregistered_identity(client, parent, teacher, care_backend):
    rid = create(client, parent, "pickup").json()["request"]["id"]
    assert decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT)).status_code == 200
    for version, name in ((1, "[TEST] 할머니"), (2, "[TEST] 이모")):
        result = client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={
            "version": version, "pickup_guardian_id": None, "pickup_name": name, "pickup_relation": "[TEST] 친척"})
        assert result.status_code == 200, result.text
        assert result.json()["care"]["pickup_name"] == name
        assert result.json()["care"]["unregistered_pickup"] and result.json()["care"]["confirmed_at"] is None
        assert decide(client, teacher, rid).json()["care"]["pickup_name"] == name
    warnings = [n for n in notices(care_backend, rid) if n["body"] == "미등록 인계자 확인"]
    assert len(warnings) == 2 and all(str(n["recipient_id"]) == str(seed.DIRECTOR) for n in warnings)
    registered = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                              json={"version": 3, "pickup_guardian_id": str(seed.PARENT)})
    assert registered.status_code == 200, registered.text
    care = registered.json()["care"]
    assert care["pickup_guardian_id"] == str(seed.PARENT) and not care["unregistered_pickup"]
    assert care["pickup_name"] not in ("[TEST] 할머니", "[TEST] 이모") and care["pickup_relation"] != "[TEST] 친척"
    title = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["request"]["title"]
    assert title.startswith(care["pickup_name"]) and "이모" not in title and care["pickup_relation"] not in title
    confirmed = decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT))
    assert confirmed.status_code == 200 and confirmed.json()["care"] == {**care, "confirmed_at": confirmed.json()["care"]["confirmed_at"]}
    assert len([n for n in notices(care_backend, rid) if n["body"] == "미등록 인계자 확인"]) == 2


@pytest.mark.parametrize("payload", [
    {"version": 1}, {"version": 0, "medication_name": "[TEST] 약"}, {"medication_name": "[TEST] 약"},
    {"version": 1, "pickup_name": "[TEST] 다른 유형"}, {"version": 1, "body": "[TEST] 원문 덮기"},
    {"version": 1, "medication_dose": "a" * 101},
])
def test_care_patch_validation_is_atomic(client, parent, teacher, care_backend, payload):
    rid = create(client, parent).json()["request"]["id"]
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    audit, notifications_before = events(care_backend, rid), notices(care_backend, rid)
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json=payload), 422, "VALIDATION_FAILED")
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json() == before
    assert events(care_backend, rid) == audit and notices(care_backend, rid) == notifications_before


def test_new_care_actions_enforce_scope_and_terminal_status(client, parent, parent_other, teacher, teacher_other, director):
    rid = create(client, parent).json()["request"]["id"]
    for actor in (teacher, director):
        err(client.post(f"{BASE}/requests/{rid}/cancel", headers=actor), 403, "FORBIDDEN_ROLE")
        err(client.patch(f"{BASE}/requests/{rid}/care", headers=actor, json={"version": 1, "medication_name": "[TEST] 약"}),
            403, "FORBIDDEN_ROLE")
    err(client.post(f"{BASE}/requests/{rid}/cancel", headers=parent_other), 404, "NOT_FOUND")
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent_other, json={"version": 1, "medication_name": "[TEST] 약"}),
        404, "NOT_FOUND")
    err(decide(client, teacher_other, rid, "reject", reason_text="[TEST] 다른 반"), 404, "NOT_FOUND")
    err(decide(client, parent, rid, "reject", reason_text="[TEST] 부모"), 403, "FORBIDDEN_ROLE")
    assert decide(client, director, rid).status_code == 200
    assert decide(client, director, rid, "complete").status_code == 200
    err(decide(client, director, rid, "reject", reason_text="[TEST] 이미 완료"), 409, "INVALID_TRANSITION")
    err(client.post(f"{BASE}/requests/{rid}/cancel", headers=parent), 409, "INVALID_TRANSITION")
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_name": "[TEST] 약"}),
        409, "INVALID_TRANSITION")
    inquiry = create(client, parent, "inquiry").json()["request"]["id"]
    for path in ("cancel", "care"):
        call = client.post if path == "cancel" else client.patch
        err(call(f"{BASE}/requests/{inquiry}/{path}", headers=parent,
                 **({"json": {"version": 1, "medication_name": "[TEST] 약"}} if path == "care" else {})),
            409, "INVALID_TRANSITION")


def test_pickup_patch_revalidates_registration_and_clears_previous_identity(client, parent, teacher, care_backend):
    rid = create(client, parent, "pickup").json()["request"]["id"]
    before = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    for guardian in (seed.PARENT_OTHER, seed.TEACHER, uuid4()):
        err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                         json={"version": 1, "pickup_guardian_id": str(guardian)}), 422, "VALIDATION_FAILED")
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json() == before
    assert decide(client, teacher, rid, pickup_guardian_id=str(seed.PARENT)).status_code == 200
    cleared = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                           json={"version": 1, "pickup_guardian_id": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["care"]["pickup_name"] is None and cleared.json()["care"]["pickup_relation"] is None
    assert cleared.json()["care"]["unregistered_pickup"]
    if care_backend == "mock":
        store.state().users[seed.PARENT].is_active = False
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE users SET is_active=false WHERE id=:id"), {"id": seed.PARENT})
    # 이미 인증된 요청 경로에서도 보호자 선택 검증은 현재 활성 등록을 봐요.
    from app.api.schemas.requests import CareUpdateIn
    from app.core.auth import CurrentUser
    from app.core.errors import ApiError
    user = CurrentUser(id=seed.PARENT, org_id=seed.ORG, role="parent")
    with pytest.raises(ApiError) as failure:
        backend.request_actions.care.update(user, UUID(rid), CareUpdateIn(version=2, pickup_guardian_id=seed.PARENT))
    assert failure.value.status == 422 and failure.value.code == "VALIDATION_FAILED"


def test_unassigned_care_changes_notify_director(client, parent, care_backend):
    if care_backend == "mock":
        store.state().classroom_staff = [s for s in store.state().classroom_staff if s.classroom_id != seed.CLASS_STAR]
    else:
        with transaction() as connection:
            connection.execute(text("DELETE FROM classroom_staff WHERE classroom_id=:id"), {"id": seed.CLASS_STAR})
    rid = create(client, parent).json()["request"]["id"]
    updated = client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "medication_name": "[TEST] 약"})
    assert updated.status_code == 200, updated.text
    assert client.post(f"{BASE}/requests/{rid}/cancel", headers=parent).status_code == 200
    rows = notices(care_backend, rid)
    assert len(rows) == 3 and all(str(n["recipient_id"]) == str(seed.DIRECTOR) for n in rows)
    assert [n["kind"] for n in rows] == ["care_requested", "care_requested", "cancelled"]


def note_input(client, teacher, care_backend, monkeypatch):
    """[TEST] 초안을 만들며 작성기에 들어간 기준 아이의 요청 입력을 받아요."""
    captured = {}
    if care_backend == "db":
        from app.modules.daily_notes import stub_writer
        original = stub_writer.write
        monkeypatch.setattr(stub_writer, "write", lambda payload: captured.update(
            {str(c["child_id"]): c["requests"] for c in payload["children"]}) or original(payload))
    else:
        original = notes.requests_for_child

        def capture(child, day):
            captured[str(child.id)] = result = original(child, day)
            return result

        monkeypatch.setattr(notes, "requests_for_child", capture)
    response = client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": store.now().date().isoformat(),
        "activities": "[TEST] 놀이", "supplies": "수건"})
    if response.status_code == 200:  # 이미 있는 입력이면 다시 만들기로 작성기를 다시 불러요
        response = client.post(f"{BASE}/daily-notes/drafts/{response.json()['input_id']}/regenerate", headers=teacher)
    assert response.status_code == 202, response.text
    return {str(r["request_id"]): r for r in captured[str(seed.CHILD)]}


@pytest.mark.parametrize("registered,pickup_time", [(True, "00:00"), (False, "23:59"), (True, None)])
def test_pickup_time_create_stores_exact_value(client, parent, teacher, care_backend, registered, pickup_time):
    result = create(client, parent, "pickup", pickup_guardian_id=str(seed.PARENT) if registered else None,
                    pickup_time=pickup_time)
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    for actor in (parent, teacher):
        assert client.get(f"{BASE}/requests/{rid}", headers=actor).json()["care"]["pickup_time"] == pickup_time
    if care_backend == "mock":
        stored = store.state().requests[UUID(rid)].care_detail
    else:
        with transaction() as connection:
            stored = connection.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})
    assert stored["pickup_time"] == pickup_time
    confirmed = decide(client, teacher, rid, **({"pickup_guardian_id": str(seed.PARENT)} if registered else {}))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["care"]["pickup_time"] == pickup_time


@pytest.mark.parametrize("value", ["4시", "24:00", "9:5", "16:60", "", 1630])
def test_pickup_time_invalid_create_and_patch_are_atomic(client, parent, teacher, value):
    err(create(client, parent, "pickup", pickup_time=value), 422, "VALIDATION_FAILED")
    rid = create(client, parent, "pickup", pickup_time="16:30").json()["request"]["id"]
    before = client.get(f"{BASE}/requests/{rid}", headers=teacher).json()
    err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                     json={"version": 1, "pickup_time": value}), 422, "VALIDATION_FAILED")
    assert client.get(f"{BASE}/requests/{rid}", headers=teacher).json() == before


@pytest.mark.parametrize("kind", ["inquiry", "consultation", "complaint", "medication"])
def test_pickup_time_rejects_other_request_types(client, parent, kind):
    err(create(client, parent, kind, pickup_time="16:30"), 422, "VALIDATION_FAILED")
    if kind == "medication":
        rid = create(client, parent, kind).json()["request"]["id"]
        for value in ("16:30", None):
            err(client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                             json={"version": 1, "pickup_time": value}), 422, "VALIDATION_FAILED")
        assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]["version"] == 1


@pytest.mark.parametrize("registered", [True, False])
def test_pickup_time_patch_add_change_clear_requires_reconfirmation(
        client, parent, teacher, care_backend, registered):
    rid = create(client, parent, "pickup", pickup_guardian_id=str(seed.PARENT) if registered else None,
                 pickup_name="[TEST] 할머니", pickup_relation="할머니").json()["request"]["id"]
    guardian = {"pickup_guardian_id": str(seed.PARENT)} if registered else {}
    for version, value in enumerate(("16:30", "17:45", None), start=1):
        confirmed = decide(client, teacher, rid, **guardian)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["care"]["confirmed_at"] is not None
        warnings = len([e for e in events(care_backend, rid) if e["detail"].get("unregistered_pickup")])
        result = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                              json={"version": version, "pickup_time": value})
        assert result.status_code == 200, result.text
        assert result.json()["request"]["status"] == "received"
        care = result.json()["care"]
        assert care["pickup_time"] == value and care["version"] == version + 1 and care["confirmed_at"] is None
        assert client.get(f"{BASE}/requests/{rid}", headers=teacher).json()["care"] == care
        err(decide(client, teacher, rid, "complete", version=version, **guardian), 409, "CARD_VERSION_CONFLICT")
        audit = events(care_backend, rid)
        assert len([e for e in audit if e["detail"].get("unregistered_pickup")]) == warnings
        assert all("pickup_time" not in e["detail"].get("pickup_snapshot", {}) for e in audit)
    if not registered:
        assert len([n for n in notices(care_backend, rid) if str(n["recipient_id"]) == str(seed.DIRECTOR)]) == 1


def test_pickup_time_survives_guardian_changes_and_omitted_patch(client, parent, teacher, care_backend):
    rid = create(client, parent, "pickup", pickup_time="16:30").json()["request"]["id"]
    for version, guardian in enumerate((None, str(seed.PARENT)), start=1):
        result = client.patch(f"{BASE}/requests/{rid}/care", headers=parent,
                              json={"version": version, "pickup_guardian_id": guardian})
        assert result.status_code == 200, result.text
        assert result.json()["care"]["pickup_time"] == "16:30"
    assert all("pickup_time" not in e["detail"].get("pickup_snapshot", {}) for e in events(care_backend, rid))


@pytest.mark.parametrize("kind", ["medication", "pickup"])
def test_care_list_pickup_time_and_completed_at_match_decisions(client, parent, teacher, director, kind):
    value = "16:30" if kind == "pickup" else None
    result = create(client, parent, kind, pickup_time=value)
    assert result.status_code == 202, result.text
    rid = result.json()["request"]["id"]
    guardian = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    for completed in (False, True):
        if completed:
            assert decide(client, teacher, rid, **guardian).status_code == 200
            done = decide(client, teacher, rid, "complete", **guardian)
            assert done.status_code == 200, done.text
            assert done.json()["care"]["pickup_time"] == value
        detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]
        assert bool(detail["completed_at"]) == completed
        for actor in (teacher, director):
            listed = client.get(BASE + "/care-requests?size=100", headers=actor)
            assert listed.status_code == 200, listed.text
            item = next(r for r in listed.json()["items"] if r["id"] == rid)
            assert item["pickup_time"] == detail["pickup_time"] == value
            assert item["completed_at"] == detail["completed_at"]


def test_legacy_pickup_time_is_null_without_extracting_body_or_changing_note(
        client, parent, teacher, care_backend, monkeypatch):
    from agents.graphs.daily_note import care_lines

    body = "[TEST] 오늘 16:30에 할머니가 데리러 가요"
    rid = create(client, parent, "pickup", pickup_guardian_id=None, body=body).json()["request"]["id"]
    if care_backend == "mock":
        store.state().requests[UUID(rid)].care_detail.pop("pickup_time")
    else:
        with transaction() as connection:
            connection.execute(text("UPDATE requests SET care_detail=care_detail-'pickup_time' WHERE id=:id"), {"id": rid})
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]["pickup_time"] is None
    request = note_input(client, teacher, care_backend, monkeypatch)[rid]
    assert request["care"]["pickup_time"] is None
    legacy = {**request, "care": {k: v for k, v in request["care"].items() if k != "pickup_time"}}
    assert care_lines([request]) == care_lines([legacy])
    assert care_lines([request])[0]["value"] == "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요."


@pytest.mark.parametrize("changed", [False, True])
def test_pickup_time_reaches_note_input_after_create_and_patch(client, parent, teacher, care_backend, monkeypatch, changed):
    rid = create(client, parent, "pickup", pickup_time="16:30").json()["request"]["id"]
    medication = create(client, parent).json()["request"]["id"]
    if changed:
        result = client.patch(f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "pickup_time": "17:45"})
        assert result.status_code == 200, result.text
    captured = note_input(client, teacher, care_backend, monkeypatch)
    assert captured[rid]["care"]["pickup_time"] == ("17:45" if changed else "16:30")
    assert captured[medication]["care"]["pickup_time"] is None


@pytest.mark.parametrize("kind,written,shown,pattern", [
    ("medication", None, None, r"^투약 완료 처리했어요$"),
    ("pickup", None, None, r"^귀가 요청을 완료 처리했어요$"),
    ("pickup", "  [TEST] 이모(010-1234-5678)께 인계했어요 ", "[TEST] 이모(010-1234-5678)께 인계했어요", None),
])
def test_completion_result_line_reaches_care_views_and_note_input(
        client, parent, teacher, care_backend, monkeypatch, kind, written, shown, pattern):
    import re

    rid = create(client, parent, kind).json()["request"]["id"]
    pickup = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]["result_line"] is None
    # 처리 결과는 완료할 때만 받아요.
    err(decide(client, teacher, rid, result_line="[TEST] 미리 쓴 결과", **pickup), 422, "VALIDATION_FAILED")
    assert decide(client, teacher, rid, **pickup).status_code == 200
    done = decide(client, teacher, rid, "complete", **pickup, **({"result_line": written} if written else {}))
    assert done.status_code == 200, done.text
    line = done.json()["care"]["result_line"]
    assert re.match(pattern, line) if pattern else line == written.strip()
    assert client.get(f"{BASE}/requests/{rid}", headers=parent).json()["care"]["result_line"] == line
    item = next(r for r in client.get(BASE + "/care-requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert (item["result_line"], item["intent"]) == (line, "ask")
    staff = next(r for r in client.get(BASE + "/requests?size=100", headers=teacher).json()["items"] if r["id"] == rid)
    assert staff["intent"] == "ask"  # 투약·귀가는 감독 AI를 거치지 않고 늘 부탁이에요
    # 완료 뒤 처음 만든 초안 입력에도 결과 원문을 그대로 넣어요. 기존 초안의 완료 동기화는 별도로 검사해요.
    assert note_input(client, teacher, care_backend, monkeypatch)[rid]["result_line"] == (shown or line)


@pytest.mark.parametrize("kind", ["medication", "pickup"])
@pytest.mark.parametrize("state", ["pending", "completed", "cancelled", "rejected"])
def test_note_care_input_and_generated_lines_match_in_both_backends(
        client, parent, teacher, care_backend, monkeypatch, kind, state):
    fields = {"medication_name": "[TEST] 시럽", "medication_dose": "5ml", "medication_time": "점심 뒤"} if kind == "medication" else {
        "pickup_guardian_id": None, "pickup_name": "[TEST] 김영희", "pickup_relation": "할머니"}
    rid = create(client, parent, kind, **fields).json()["request"]["id"]
    if state == "completed":
        assert decide(client, teacher, rid).status_code == 200
        assert decide(client, teacher, rid, "complete", result_line="[TEST] 13시에 처리했어요").status_code == 200
    elif state == "cancelled":
        assert client.post(f"{BASE}/requests/{rid}/cancel", headers=parent).status_code == 200
    elif state == "rejected":
        assert decide(client, teacher, rid, "reject", reason_text="[TEST] 반려 사유").status_code == 200
    request = note_input(client, teacher, care_backend, monkeypatch)[rid]
    assert set(request) == {"request_id", "type", "text", "result_line", "care"}
    assert all(request["care"][key] == value for key, value in fields.items())
    assert bool(request["care"]["completed_at"]) == (state == "completed")
    listed = client.get(BASE + "/daily-notes", headers=teacher, params={
        "date": store.now().date().isoformat(), "classroom_id": str(seed.CLASS_STAR)}).json()["items"]
    note = next(n for n in listed if n["child_id"] == str(seed.CHILD))
    lines = [item for item in note["content"]["items"] if item["source"].get("request_id") == rid]
    checks = [c for c in note["open_checks"] if c.get("request_id") == rid]
    if state in ("cancelled", "rejected"):
        assert lines == checks == []
    else:
        [line] = lines
        assert line["key"] == kind and line["label"] == "보호자 요청"
        expected = "[TEST] 시럽 5ml, 점심 뒤" if kind == "medication" else "[TEST] 김영희(할머니) 인계 요청이 있었어요"
        if state == "completed":
            expected += " — [TEST] 13시에 처리했어요"
        elif kind == "medication":
            expected += " 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)"
        assert line["value"] == expected
        assert [c["kind"] for c in checks] == (["sensitive"] if kind == "medication" else [])


def test_pending_medication_is_counted_for_staff_but_never_blocks_sending(client, parent, teacher, care_backend):
    day = store.now().date().isoformat()

    def pending(headers=teacher):
        params = {"date": day, **({} if headers is parent else {"classroom_id": str(seed.CLASS_STAR)})}
        response = client.get(BASE + "/daily-notes", headers=headers, params=params)
        assert response.status_code == 200, response.text
        return response.json()["pending_medication_count"]

    before = pending()
    rid = create(client, parent).json()["request"]["id"]
    create(client, parent, "pickup")  # 귀가는 세지 않아요
    assert pending() == before + 1 and pending(parent) is None
    assert client.post(BASE + "/daily-notes/drafts", headers=teacher, json={
        "classroom_id": str(seed.CLASS_STAR), "note_date": day, "activities": "[TEST] 놀이", "supplies": "수건"}).status_code == 202
    listed = client.get(BASE + "/daily-notes", headers=teacher, params={"date": day, "classroom_id": str(seed.CLASS_STAR)})
    for note in listed.json()["items"]:
        assert client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
            "confirm": True, "resolved_checks": [c["id"] for c in note["open_checks"]]}).status_code == 200
    sent = client.post(BASE + "/daily-notes/send", headers=teacher, json={"classroom_id": str(seed.CLASS_STAR), "note_date": day})
    assert sent.status_code == 200, sent.text
    assert sent.json()["sent_count"] == len(listed.json()["items"]) and pending() == before + 1
    for action in ("confirm", "complete"):
        assert decide(client, teacher, rid, action).status_code == 200
    assert pending() == before


@pytest.mark.parametrize("kind,field", [("pickup", "pickup_name"), ("medication", "medication_name")])
def test_parent_stale_care_copy_describes_request_without_guessing_actor(client, parent, kind, field):
    rid = create(client, parent, kind).json()["request"]["id"]
    path = f"{BASE}/requests/{rid}/care"
    body = {"version": 1, field: "[TEST] 보호자가 고침"}
    assert client.patch(path, headers=parent, json=body).status_code == 200
    response = client.patch(path, headers=parent, json=body)
    err(response, 409, "CARD_VERSION_CONFLICT")
    assert response.json()["error"]["message"] == "요청 내용이 바뀌었어요. 최신 내용을 확인하고 다시 고쳐 주세요."


def test_words_never_make_a_registered_guardian(client, parent, teacher, care_backend):
    """관계나 이름을 글·칸에서 읽은 것만으로는 등록된 분이 아니에요("엄마 친구가 가요"의 엄마). 보호자가 등록된 분을 고른 것만 등록이에요"""
    care = lambda **f: client.get(f"{BASE}/requests/{create(client, parent, 'pickup', **f).json()['request']['id']}", headers=teacher).json()["care"]  # noqa: E731
    for relation in ("엄마", "아빠", "할머니"):
        assert care(pickup_guardian_id=None, pickup_relation=relation)["unregistered_pickup"] is True, relation
    chosen = care(pickup_guardian_id=str(seed.PARENT))
    assert chosen["unregistered_pickup"] is False and chosen["pickup_guardian_id"] == str(seed.PARENT), chosen


@pytest.mark.parametrize("kind,word", [("medication", "투약"), ("pickup", "하원")])
def test_undo_tells_the_requesting_parent_with_the_reason(client, parent, teacher, care_backend, kind, word):
    """[TEST] 완료 알림을 받은 보호자가 약을 먹었거나 인계된 줄 알지 않게, 되돌리면 요청한 보호자에게 이유와 함께 알려요."""
    rid = create(client, parent, kind).json()["request"]["id"]
    who = {"pickup_guardian_id": str(seed.PARENT)} if kind == "pickup" else {}
    assert decide(client, teacher, rid, **who).status_code == 200
    assert decide(client, teacher, rid, "complete", **who).status_code == 200
    assert not [n for n in notices(care_backend, rid) if n["kind"] == "care_undone"]
    assert decide(client, teacher, rid, "undo", reason_text="[TEST] 다른 아이 것을 눌렀어요").status_code == 200
    undone = [(str(n["recipient_id"]), n["title"], n["body"]) for n in notices(care_backend, rid) if n["kind"] == "care_undone"]
    assert undone == [(str(seed.PARENT), "선생님이 완료를 되돌렸어요",
                       f"선생님이 {word} 완료를 되돌렸어요. 아직 {word} 전이에요. 이유: [TEST] 다른 아이 것을 눌렀어요")]
