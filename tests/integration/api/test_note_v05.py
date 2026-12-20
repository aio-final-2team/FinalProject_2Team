"""v0.5의 원본·이력·재생성·개인 기억을 같은 HTTP 시험으로 대조한다."""

from db.seeds.pii import seed_event_query
from db.seeds.pii import fixture_json_rewrite, seed_text


import json
from copy import deepcopy
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from app.core.field_crypto import encrypt

from app.mock import seed, store
from app.mock.records import Memory
from app.api.schemas.actions import NoteContent
from tests.integration.api.helpers import BASE, err
from tests.integration.api.test_daily_notes import (
    batch, confirm_all, note_backend as note_backend, note_flow_backend as note_flow_backend,
)
from tests.integration.api.test_resources import draft, note_list


@pytest.fixture(autouse=True)
def _memory_backend(note_backend, monkeypatch):
    from app import backend
    if note_backend == "db":
        from app.modules.memories import memories
    else:
        from app.mock import memories
    monkeypatch.setattr(backend, "memories", memories)


def saved_content(content):
    """조회 전용 request_status를 빼고 저장 계약을 비교해요."""
    return NoteContent.model_validate(content).model_dump(mode="json")


def stored(note_backend, note_id):
    if note_backend == "mock":
        note = store.state().notes[UUID(note_id)]
        result = {"content": note.content, "ai_original": note.ai_original}
    else:
        from app.core.db import transaction
        with transaction() as connection:
            result = dict(connection.execute(seed_text(connection, "SELECT content,ai_original FROM daily_notes WHERE id=:id", reads=('daily_notes.content', 'daily_notes.ai_original')),
                                             {"id": note_id}).mappings().one())
    return {key: NoteContent.model_validate(value).model_dump(mode="json") for key, value in result.items()}


def events(note_backend, note_id):
    if note_backend == "mock":
        return [e.__dict__ for e in store.state().events if str(e.daily_note_id) == note_id]
    from app.core.db import transaction
    with transaction() as connection:
        return [dict(row) for row in connection.execute(seed_event_query(connection, """SELECT id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at,daily_note_id FROM events WHERE daily_note_id=:id ORDER BY id"""),
                                                       {"id": note_id}).mappings()]


def regenerate(client, teacher, input_id):
    return client.post(f"{BASE}/daily-notes/drafts/{input_id}/regenerate", headers=teacher)


def test_first_original_survives_edits_confirm_send_and_events_link_only_the_note(client, teacher, note_backend):
    input_id = draft(client, teacher).json()["input_id"]
    notes = note_list(client, teacher).json()["items"]
    note = next(n for n in notes if n["open_checks"])
    original = deepcopy(note["content"])
    edited = deepcopy(original)
    edited["items"][0]["value"] = "[TEST] 선생님이 고친 하루"
    response = client.patch(f"{BASE}/daily-notes/{note['id']}", headers=teacher, json={
        "content": edited, "resolved_checks": [c["id"] for c in note["open_checks"]], "confirm": True})
    assert response.status_code == 200, response.text
    confirm_all(client, teacher, [n for n in notes if n["id"] != note["id"]])
    assert client.post(BASE + "/daily-notes/send", headers=teacher, json=batch()).json() == {"sent_count": 20}
    assert stored(note_backend, note["id"]) == {"content": saved_content(edited), "ai_original": saved_content(original)}
    history = events(note_backend, note["id"])
    resolved = note["open_checks"] if note_backend == "db" else []
    assert [e["action"] for e in history] == ["daily_note_drafted", "daily_note_edited",
                                             *(["daily_note_check_resolved"] * len(resolved)),
                                             "daily_note_confirmed", "daily_note_sent"]
    assert all(e["request_id"] is None and e["card_id"] is None for e in history)
    assert [e["actor_type"] for e in history] == ["agent", "user", *(["user"] * len(resolved)), "user", "user"]
    assert history[-1]["from_status"] == "ready" and history[-1]["to_status"] == "sent"
    assert all(str(e["actor_id"]) == str(seed.TEACHER) for e in history[1:])
    assert not any("선생님이" in json.dumps(e["detail"], ensure_ascii=False) for e in history)
    if note_backend == "db":
        detail = history[1]["detail"]
        assert set(detail) == {"trace_id", "edit", "chars_before", "chars_after", "version_from", "version_to",
                               "seconds_since_draft"}
        assert set(detail["edit"]) == {"ai_chars", "final_chars", "edit_distance", "edit_ratio", "unchanged",
                                       "seconds_draft_to_confirm", "seconds_confirm_to_send"}
        assert all(value is None or isinstance(value, (int, float)) for value in detail["edit"].values())
        assert (detail["chars_before"], detail["chars_after"]) == (detail["edit"]["ai_chars"], detail["edit"]["final_chars"])
        assert detail["version_to"] == detail["version_from"] + 1
        assert detail["seconds_since_draft"] >= 0
    for row, check in zip(history[2:2 + len(resolved)], resolved, strict=True):
        assert row["detail"] == {"trace_id": row["detail"]["trace_id"], "check_kind": check["kind"], "action": "keep"}
    private_texts = [line["value"] for content in (original, edited) for line in content["items"]]
    private_texts += [check[field] for check in note["open_checks"] for field in ("problem", "action", "sentence")
                      if check.get(field)]
    details = json.dumps([row["detail"] for row in history], ensure_ascii=False)
    assert all(json.dumps(value, ensure_ascii=False)[1:-1] not in details for value in private_texts if value)
    err(regenerate(client, teacher, input_id), 409, "INVALID_TRANSITION")


def test_regenerate_preserves_edited_notes_and_ready_including_check_ids(client, teacher, note_backend):
    input_id = draft(client, teacher).json()["input_id"]
    before = {n["id"]: n for n in note_list(client, teacher).json()["items"]}
    ready = next(n for n in before.values() if not n["open_checks"])
    confirm_all(client, teacher, [ready])
    ready = next(n for n in note_list(client, teacher).json()["items"] if n["id"] == ready["id"])
    target = next(n for n in before.values() if n["open_checks"])
    edited = deepcopy(target["content"])
    edited["items"][0]["value"] = "[TEST] 임시 수정"
    assert client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher,
                        json={"content": edited}).status_code == 200
    target = next(n for n in note_list(client, teacher).json()["items"] if n["id"] == target["id"])
    response = regenerate(client, teacher, input_id)
    assert response.status_code == 202, response.text
    assert response.json()["kept_edited"] == 1
    assert client.get(f"{BASE}/daily-notes/drafts/{input_id}", headers=teacher).json() == {
        "input_id": input_id, "draft_status": "succeeded", "error": None}
    after = {n["id"]: n for n in note_list(client, teacher).json()["items"]}
    assert after.keys() == before.keys() and after[ready["id"]] == ready
    for note_id in before:
        assert stored(note_backend, note_id)["ai_original"] == saved_content(before[note_id]["content"])
        assert after[note_id]["content"] == (edited if note_id == target["id"] else before[note_id]["content"])
        history = events(note_backend, note_id)
        assert sum(e["action"] == "daily_note_drafted" for e in history) == (1 if note_id in (ready["id"], target["id"]) else 2)
    assert after[target["id"]] == target
    regenerated = next(n for nid, n in after.items() if nid not in (target["id"], ready["id"]))
    assert events(note_backend, regenerated["id"])[-1]["detail"]["regenerated_by"] == str(seed.TEACHER)
    confirm_all(client, teacher, list(after.values()))
    assert regenerate(client, teacher, input_id).status_code == 202
    assert all(n["status"] == "ready" for n in note_list(client, teacher).json()["items"])


@pytest.mark.parametrize("status", ["failed", "queued", "running"])
def test_regenerate_recovers_failed_or_stopped_input(client, teacher, note_backend, status):
    input_id = draft(client, teacher).json()["input_id"]
    if note_backend == "mock":
        entry = store.state().note_inputs[UUID(input_id)]
        entry.draft_status = status
        entry.created_at -= timedelta(days=1)
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE daily_note_inputs SET draft_status=:status, created_at=created_at-interval '1 day' WHERE id=:id"),
                               {"id": input_id, "status": status})
            fixture_json_rewrite(connection, 'cards.draft', 'subject_id=:id', {"id": input_id}, lambda value, values: {k:v for k,v in value.items() if k!='draft_started_at'})
    response = regenerate(client, teacher, input_id)
    assert response.status_code == 202, response.text
    assert client.get(f"{BASE}/daily-notes/drafts/{input_id}", headers=teacher).json()["draft_status"] == "succeeded"
    assert note_list(client, teacher).json()["total"] == 20


def test_regenerate_updates_last_ai_original_then_teacher_edit_keeps_it(client, teacher, note_backend):
    input_id = draft(client, teacher).json()["input_id"]
    before = note_list(client, teacher).json()["items"][0]
    if note_backend == "mock":
        store.state().note_inputs[UUID(input_id)].activities = "[TEST] 새 AI 초안"
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(seed_text(connection, "UPDATE daily_note_inputs SET activities=:_pii_activities WHERE id=:id", writes={'_pii_activities': 'daily_note_inputs.activities'}, defaults={'_pii_activities': '[TEST] 새 AI 초안'}),
                               {"id": input_id})
    assert regenerate(client, teacher, input_id).json()["kept_edited"] == 0
    after = next(n for n in note_list(client, teacher).json()["items"] if n["id"] == before["id"])
    assert after["content"] != before["content"]
    assert stored(note_backend, after["id"])["ai_original"] == saved_content(after["content"])
    edited = deepcopy(after["content"])
    edited["items"][0]["value"] = "[TEST] 새 초안을 받은 뒤 선생님 수정"
    assert client.patch(f"{BASE}/daily-notes/{after['id']}", headers=teacher, json={"content": edited}).status_code == 200
    assert regenerate(client, teacher, input_id).json()["kept_edited"] == 1
    assert stored(note_backend, after["id"]) == {"content": saved_content(edited), "ai_original": saved_content(after["content"])}


@pytest.mark.parametrize("restored", [False, True])
def test_regenerate_refreshes_request_only_changes_but_keeps_restored_edit_history(
        client, teacher, parent, note_flow_backend, restored):
    input_id = draft(client, teacher).json()["input_id"]
    target = next(n for n in note_list(client, teacher).json()["items"] if n["child_id"] == str(seed.CHILD))
    request_id = None
    if restored:
        changed = deepcopy(target["content"])
        changed["items"][0]["value"] = "[TEST] 과거 수정"
        for content in (changed, target["content"]):
            assert client.patch(f"{BASE}/daily-notes/{target['id']}", headers=teacher, json={"content": content}).status_code == 200
    else:
        response = client.post(BASE + "/requests", headers=parent, json={
            "client_request_id": str(uuid4()), "child_id": str(seed.CHILD), "type": "pickup",
            "body": "[TEST] 오늘 엄마가 데리러 가요", "pickup_guardian_id": str(seed.PARENT)})
        assert response.status_code == 202, response.text
        request_id = response.json()["request"]["id"]
    before = stored(note_flow_backend, target["id"])
    assert (before["content"] == before["ai_original"]) is restored
    assert any(e["action"] == "daily_note_edited" for e in events(note_flow_backend, target["id"])) is restored
    if note_flow_backend == "mock":
        store.state().note_inputs[UUID(input_id)].activities = "[TEST] 요청 뒤 새 활동"
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(seed_text(connection, "UPDATE daily_note_inputs SET activities=:_pii_activities WHERE id=:id", writes={'_pii_activities': 'daily_note_inputs.activities'}, defaults={'_pii_activities': '[TEST] 요청 뒤 새 활동'}),
                               {"id": input_id})
    assert regenerate(client, teacher, input_id).json()["kept_edited"] == int(restored)
    after = stored(note_flow_backend, target["id"])
    if restored:
        assert after == before
    else:
        assert after["content"] != before["content"] and after["content"] == after["ai_original"]
        assert any(line["value"] == "[TEST] 요청 뒤 새 활동" for line in after["content"]["items"])
        assert any(line["source"].get("request_id") == request_id for line in after["content"]["items"])
    assert sum(e["action"] == "daily_note_drafted" for e in events(note_flow_backend, target["id"])) == (1 if restored else 2)


@pytest.mark.parametrize("status", ["queued", "running"])
def test_regenerate_reuses_fresh_active_job_without_new_events(client, teacher, note_backend, status):
    input_id = draft(client, teacher).json()["input_id"]
    target = note_list(client, teacher).json()["items"][0]
    before = events(note_backend, target["id"])
    if note_backend == "mock":
        store.state().note_inputs[UUID(input_id)].draft_status = status
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE daily_note_inputs SET draft_status=:status WHERE id=:id"),
                               {"id": input_id, "status": status})
    response = regenerate(client, teacher, input_id)
    assert response.status_code == 202 and response.json() == {
        "input_id": input_id, "draft_status": status, "error": None, "kept_edited": 0}
    assert events(note_backend, target["id"]) == before


def test_noop_patch_check_resolution_and_confirmation_return_do_not_mark_edited(client, teacher, note_backend):
    input_id = draft(client, teacher).json()["input_id"]
    target = next(n for n in note_list(client, teacher).json()["items"] if n["open_checks"])
    path = f"{BASE}/daily-notes/{target['id']}"
    for body in ({}, {"confirm": False}, {"content": target["content"]},
                 {"resolved_checks": [c["id"] for c in target["open_checks"]]}, {"confirm": True}, {"confirm": False}):
        assert client.patch(path, headers=teacher, json=body).status_code == 200
    history = events(note_backend, target["id"])
    resolved = target["open_checks"] if note_backend == "db" else []
    expected_actions = ["daily_note_drafted", *(["daily_note_check_resolved"] * len(resolved)),
                        "checked", "daily_note_confirmed", "returned"]
    assert [e["action"] for e in history] == expected_actions
    assert history[1 + len(resolved)]["from_status"] == "needs_check" and history[1 + len(resolved)]["to_status"] == "draft"
    assert history[-1]["from_status"] == "ready" and history[-1]["to_status"] == "draft"
    assert str(history[-1]["actor_id"]) == str(seed.TEACHER)
    for row, check in zip(history[1:1 + len(resolved)], resolved, strict=True):
        assert row["actor_type"] == "user" and str(row["actor_id"]) == str(seed.TEACHER)
        assert row["detail"] == {"trace_id": row["detail"]["trace_id"], "check_kind": check["kind"], "action": "keep"}
    assert regenerate(client, teacher, input_id).json()["kept_edited"] == 0
    regenerated = events(note_backend, target["id"])
    assert [e["action"] for e in regenerated] == [*expected_actions,
        *(["daily_note_regenerated"] if note_backend == "db" else []), "daily_note_drafted"]
    if note_backend == "db":
        detail = regenerated[-2]["detail"]
        assert set(detail) == {"trace_id", "prev_ai_sha", "new_ai_sha", "trigger"}
        assert detail["trigger"] == "teacher_regenerate"
        for key in ("prev_ai_sha", "new_ai_sha"):
            assert len(detail[key]) == 64 and all(char in "0123456789abcdef" for char in detail[key])
    private_texts = [line["value"] for line in target["content"]["items"]]
    private_texts += [check[field] for check in target["open_checks"] for field in ("problem", "action", "sentence")
                      if check.get(field)]
    details = json.dumps([row["detail"] for row in regenerated], ensure_ascii=False)
    assert all(json.dumps(value, ensure_ascii=False)[1:-1] not in details for value in private_texts if value)


def test_regenerate_scopes_and_roles(client, teacher, teacher_other, parent, director):
    input_id = draft(client, teacher).json()["input_id"]
    for headers, status, code in (({}, 401, "UNAUTHENTICATED"), (teacher_other, 404, "NOT_FOUND"),
                                  (parent, 403, "FORBIDDEN_ROLE"), (director, 403, "FORBIDDEN_ROLE")):
        err(regenerate(client, headers, input_id), status, code)
    err(regenerate(client, teacher, uuid4()), 404, "NOT_FOUND")
    err(regenerate(client, teacher, "bad"), 422, "VALIDATION_FAILED")


def test_regenerate_blocks_even_one_sent_note_without_changing_batch(client, teacher, note_backend):
    input_id = draft(client, teacher).json()["input_id"]
    target = next(n for n in note_list(client, teacher).json()["items"] if not n["open_checks"])
    confirm_all(client, teacher, [target])
    if note_backend == "mock":
        store.state().notes[UUID(target["id"])].status = "sent"
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("UPDATE daily_notes SET status='sent' WHERE id=:id"), {"id": target["id"]})
    before = note_list(client, teacher).json()
    err(regenerate(client, teacher, input_id), 409, "INVALID_TRANSITION")
    assert note_list(client, teacher).json() == before


@pytest.fixture
def memory_ids(note_backend):
    rows = [(seed.TEACHER, "tone", "[TEST] 짧은 문장"), (seed.TEACHER, "preference", "[TEST] 선호"),
            (seed.TEACHER, "rejection_reason", "[TEST] 이전 이유"), (seed.TEACHER_OTHER, "tone", "[TEST] 남의 기억")]
    ids = []
    for index, (owner, kind, content) in enumerate(rows):
        at = store.now() - timedelta(days=index)
        if note_backend == "mock":
            mid = store.state().next_int()
            store.state().memories[mid] = Memory(mid, seed.ORG, owner, kind, content, created_at=at)
        else:
            from app.core.db import transaction
            with transaction() as connection:
                mid = connection.scalar(seed_text(connection, """
                    INSERT INTO memories (org_id,owner_id,kind,content,created_at)
                    VALUES (:org,:owner,:kind,:content,:at) RETURNING id
                """, writes={"content": 'memories.content'}), {"org": seed.ORG, "owner": owner, "kind": kind, "content": content, "at": at})
        ids.append(mid)
    other_org, other_user = uuid4(), uuid4()
    if note_backend == "mock":
        mid = store.state().next_int()
        store.state().memories[mid] = Memory(mid, other_org, other_user, "tone", "[TEST] 다른 기관")
    else:
        from app.core.db import transaction
        with transaction() as connection:
            connection.execute(text("INSERT INTO organizations (id,name) VALUES (:id,'[TEST] 다른 기관')"),
                               {"id": other_org})
            connection.execute(text("""
                INSERT INTO users (id,org_id,role,login_id,password_hash,display_name)
                SELECT :id,:org,'teacher',:login,password_hash,:_pii_name FROM users WHERE id=:source
            """), {"id": other_user, "org": other_org, "login": f"test-{other_user}", "source": seed.TEACHER, "_pii_name": encrypt("[TEST] 다른 기관 담임", field="users.display_name")})
            mid = connection.scalar(seed_text(connection, """
                INSERT INTO memories (org_id,owner_id,kind,content)
                VALUES (:org,:owner,'tone',:_pii_content) RETURNING id
            """, writes={'_pii_content': 'memories.content'}, defaults={'_pii_content': "[TEST] 다른 기관"}), {"org": other_org, "owner": other_user})
    ids.append(mid)
    return ids


def test_memories_are_private_filtered_paginated_and_soft_deleted(client, teacher, teacher_other, memory_ids, note_backend):
    response = client.get(BASE + "/memories", headers=teacher).json()
    assert response["total"] == 3 + (note_backend == "mock")
    assert [m["id"] for m in response["items"] if m["source"] == "memory"] == memory_ids[:3]
    assert set(next(m for m in response["items"] if m["source"] == "memory")) == {"id", "kind", "reason_code", "content", "structured", "created_at", "title", "child_id", "child_name", "confirm_status", "confirmed_at", "source"}
    filtered = client.get(BASE + "/memories", headers=teacher, params={"kind": "tone"}).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == memory_ids[0]
    pages = [client.get(BASE + "/memories", headers=teacher, params={"size": 1, "page": p,
             "sort": "created_at"}).json() for p in range(1, response["total"]+1)]
    assert [p["items"][0]["id"] for p in pages if p["items"][0]["source"] == "memory"] == memory_ids[:3][::-1]
    err(client.delete(f"{BASE}/memories/{memory_ids[3]}", headers=teacher), 404, "NOT_FOUND")
    err(client.delete(f"{BASE}/memories/{memory_ids[4]}", headers=teacher), 404, "NOT_FOUND")
    err(client.delete(f"{BASE}/memories/999999", headers=teacher), 404, "NOT_FOUND")
    deleted = client.delete(f"{BASE}/memories/{memory_ids[0]}", headers=teacher)
    assert deleted.status_code == 204 and deleted.content == b""
    assert client.get(BASE + "/memories", headers=teacher, params={"kind": "tone"}).json()["items"] == []
    assert client.get(BASE + "/memories", headers=teacher_other).json()["total"] == 1
    err(client.delete(f"{BASE}/memories/{memory_ids[0]}", headers=teacher), 404, "NOT_FOUND")
    if note_backend == "mock":
        assert store.state().memories[memory_ids[0]].deleted_at is not None
    else:
        from app.core.db import transaction
        with transaction() as connection:
            assert connection.scalar(text("SELECT deleted_at FROM memories WHERE id=:id"),
                                     {"id": memory_ids[0]}) is not None


def test_memory_empty_validation_and_role_permissions(client, teacher, parent, director):
    assert client.get(BASE + "/memories?kind=tone", headers=teacher).json() == {"items": [], "total": 0, "page": 1, "size": 20, "saved_answers": [], "rules": []}
    for params in ({"kind": "unknown"}, {"page": 0}, {"size": 101}, {"sort": "content"}):
        err(client.get(BASE + "/memories", headers=teacher, params=params), 422, "VALIDATION_FAILED")
    err(client.delete(BASE + "/memories/0", headers=teacher), 422, "VALIDATION_FAILED")
    for method,path in (("GET","/memories"),("DELETE","/memories/1")):
        err(client.request(method,BASE+path),401,"UNAUTHENTICATED")
    for headers in (parent,director):
        assert client.get(BASE+"/memories",headers=headers).status_code==200
        err(client.delete(BASE+"/memories/1",headers=headers),404,"NOT_FOUND")


def test_memory_list_huge_page_is_empty(client, teacher, memory_ids, note_backend):
    for page in (10**17, 10**30):
        response = client.get(BASE + "/memories", headers=teacher, params={"page": page, "size": 100})
        assert response.status_code == 200, response.text
        result=response.json()
        assert result["items"]==[] and result["total"]==3+(note_backend=="mock") and result["page"]==page
