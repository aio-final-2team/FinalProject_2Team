"""[TEST] 모의·DB 공유 HTTP로 델타 알레르기 합치기·직접 편집 안전장치·검토 1~10번 항목을 확인해요."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app import backend
from app.core.db import transaction
from app.mock import seed, store
from tests.integration.api import test_memories

memory_backend = test_memories.memory_backend


def _login(client, login_id):
    res = client.post("/api/v1/auth/login", json={"login_id": login_id, "password": seed.DEMO_PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _names():
    return [c["display_name"] for c in seed.CHILDREN]


def _make_request(mode, body, *, child_id=None, requester_id=None):
    child_id = child_id or seed.CHILD
    requester_id = requester_id or seed.PARENT
    req_id = uuid4()
    if mode == "db":
        with transaction() as conn:
            classroom_id = conn.scalar(text("SELECT classroom_id FROM children WHERE id=:id"), {"id": child_id})
            conn.execute(text("""
                INSERT INTO requests(id,org_id,classroom_id,child_id,requester_id,type,status,title,body,client_request_id)
                VALUES (:id,:org,:room,:child,:owner,'inquiry','sent_or_booked',:title,:body,:cid)
            """), {"id": req_id, "org": seed.ORG, "room": classroom_id, "child": child_id,
                   "owner": requester_id, "title": body[:40], "body": body, "cid": str(req_id)})
    else:
        child = store.state().children[child_id]
        store.state().requests[req_id] = store.Request(
            req_id, seed.ORG, child.classroom_id, child_id, requester_id, str(req_id),
            "inquiry", body, title=body[:40], status="sent_or_booked",
        )
    return dict(id=req_id, org_id=seed.ORG, requester_id=requester_id, child_id=child_id, body=body)


def _save(mode, req, candidates, existing=()):
    if mode == "db":
        with transaction() as conn:
            backend.memories.save_parent_candidates(conn, req, candidates, _names(), existing)
    else:
        backend.memories.save_parent_candidates(req, candidates, _names(), existing)


def _insert_memory(mode, *, owner_id=None, child_id=None, content, structured, confirm_status="confirmed"):
    owner_id = owner_id or seed.PARENT
    child_id = child_id or seed.CHILD
    if mode == "db":
        import json
        with transaction() as conn:
            return conn.scalar(text("""
                INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,confirmed_at)
                VALUES (:org,:owner,:child,'care_note',:content,CAST(:data AS jsonb),:status,
                        CASE WHEN :status='confirmed' THEN now() END) RETURNING id
            """), {"org": seed.ORG, "owner": owner_id, "child": child_id, "content": content,
                   "data": json.dumps(structured), "status": confirm_status})
    from app.mock.records import Memory
    mid = store.state().next_int()
    now = store.now()
    store.state().memories[mid] = Memory(
        mid, seed.ORG, owner_id, "care_note", content, structured=dict(structured),
        child_id=child_id, confirm_status=confirm_status,
        confirmed_at=now if confirm_status == "confirmed" else None, created_at=now,
    )
    return mid


def _add_second_guardian(mode, child_id=seed.CHILD, user_id=seed.PARENT_OTHER):
    if mode == "db":
        with transaction() as conn:
            conn.execute(text("""
                INSERT INTO child_guardians(org_id,child_id,user_id,relation)
                VALUES (:org,:child,:user,'father') ON CONFLICT DO NOTHING
            """), {"org": seed.ORG, "child": child_id, "user": user_id})
    else:
        child = store.state().children[child_id]
        if user_id not in child.guardian_ids:
            child.guardian_ids.append(user_id)


def _confirmed_notes(mode, child_id=seed.CHILD):
    if mode == "db":
        with transaction() as conn:
            return backend.memories.classroom_care_notes(conn, seed.ORG, [child_id]).get(child_id, [])
    return backend.memories.classroom_care_notes(seed.ORG, {child_id}).get(child_id, [])


def test_direct_edit_empty_body_clear_all_base_ids_conflict_and_preserves_pending_and_legacy(
    client, parent, parent_other, teacher, memory_backend
):
    """[TEST] 검토 1·2·4·9번: 빈 요청 422, clear_all 필수, base_ids 충돌 409, 옛 메모·타 보호자 대기 후보 보존."""
    child_id = seed.CHILD
    path = f"/api/v1/children/{child_id}/allergies"

    # 권한·빈 요청 차단(검토 4번)
    assert client.put(path, headers=teacher, json={"items": ["우유"]}).status_code == 403
    assert client.put(path, headers=parent_other, json={"items": ["우유"]}).status_code == 404
    assert client.put(path, headers=parent, json={}).status_code == 422
    assert client.put(path, headers=parent, json={"items": None}).status_code == 422
    assert client.put(path, headers=parent, json={"items": []}).status_code == 422

    # 품목 미정 옛 메모(#1) + 본문에만 메밀이 더 있는 옛 메모(#9) + 둘째 보호자 대기 후보(#2b) 준비
    _add_second_guardian(memory_backend, child_id, seed.PARENT_OTHER)
    unknown_id = _insert_memory(
        memory_backend, content="견과류는 호두까지 조심해 주세요.",
        structured={"category": "알레르기", "items": None},
    )
    partial_id = _insert_memory(
        memory_backend, content="우유, 땅콩, 메밀 알레르기가 있어요.",
        structured={"category": "알레르기", "items": ["우유", "땅콩"]},
    )
    dad_req = _make_request(memory_backend, "[TEST] 새우도 못 먹어요", requester_id=seed.PARENT_OTHER)
    _save(memory_backend, dad_req, [dict(kind="care_note", content="새우 알레르기가 있어요.",
                                         structured=dict(category="알레르기", added=["새우"]))])
    dad_cands = client.get(f"/api/v1/requests/{dad_req['id']}", headers=parent_other).json()["memory_candidates"]
    assert len(dad_cands) == 1

    # 엄마가 직접 달걀을 저장해도 옛 메모 둘과 아빠의 대기 후보는 그대로 남아요(#2a, #2b, #9)
    res = client.put(path, headers=parent, json={"items": ["달걀"], "base_ids": [unknown_id, partial_id]})
    assert res.status_code == 200, res.text
    egg_id = res.json()["memory_id"]
    notes = _confirmed_notes(memory_backend, child_id)
    assert {n["id"] for n in notes} == {unknown_id, partial_id, egg_id}
    assert any("메밀" in n["content"] for n in notes)
    assert len(client.get(f"/api/v1/requests/{dad_req['id']}", headers=parent_other).json()["memory_candidates"]) == 1

    # 그사이 바뀐 목록에 낡은 base_ids로 저장하면 409(#2c)
    stale = client.put(path, headers=parent_other, json={"items": ["복숭아"], "base_ids": [unknown_id, partial_id]})
    assert stale.status_code == 409

    # clear_all=true로 관리 품목만 비워도 선택하지 않은 옛 메모는 남고, remove_note_ids로 고른 옛 메모만 지워져요
    clear = client.put(path, headers=parent, json={
        "items": [], "clear_all": True,
        "base_ids": [unknown_id, partial_id, egg_id],
        "remove_note_ids": [unknown_id],
    })
    assert clear.status_code == 200 and clear.json()["items"] == []
    left_ids = {n["id"] for n in _confirmed_notes(memory_backend, child_id)}
    assert left_ids == {partial_id}
    # 아빠 대기 후보는 여전히 살아 있어 확정할 수 있어요
    assert client.post(f"/api/v1/memories/{dad_cands[0]['id']}/confirm",
                       headers=parent_other, json={"decision": "remember"}).status_code == 200
    assert any("새우" in n["content"] for n in _confirmed_notes(memory_backend, child_id))


def test_consecutive_messages_and_two_guardians_same_message_both_survive(client, parent, parent_other, memory_backend):
    """[TEST] 검토 6(a)·6(b)번: 연달아 두 글을 보내거나 엄마·아빠가 같은 말을 써도 409 없이 둘 다 남아요."""
    child_id = seed.CHILD
    _add_second_guardian(memory_backend, child_id, seed.PARENT_OTHER)
    assert client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]}).status_code == 200

    # 6(a): '달걀도'와 '새우도'를 연달아 보내고 차례로 기억하기 -> 409 없이 넷 모두 남아요
    req_a = _make_request(memory_backend, "[TEST] 달걀도 못 먹어요")
    req_b = _make_request(memory_backend, "[TEST] 새우도 못 먹어요")
    _save(memory_backend, req_a, [dict(kind="care_note", content="달걀", structured=dict(category="알레르기", added=["달걀"]))])
    _save(memory_backend, req_b, [dict(kind="care_note", content="새우", structured=dict(category="알레르기", added=["새우"]))])
    cand_a, = client.get(f"/api/v1/requests/{req_a['id']}", headers=parent).json()["memory_candidates"]
    cand_b, = client.get(f"/api/v1/requests/{req_b['id']}", headers=parent).json()["memory_candidates"]
    assert client.post(f"/api/v1/memories/{cand_a['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200

    # 두 번째 카드는 최신 목록(우유·땅콩·달걀) 기준으로 다시 합쳐서 보여 주고 200으로 확정돼요
    cand_b_live, = client.get(f"/api/v1/requests/{req_b['id']}", headers=parent).json()["memory_candidates"]
    assert cand_b_live["existing_items"] == ["우유", "땅콩", "달걀"]
    assert cand_b_live["items"] == ["우유", "땅콩", "달걀", "새우"]
    assert client.post(f"/api/v1/memories/{cand_b['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    notes = _confirmed_notes(memory_backend, child_id)
    assert len(notes) == 1 and all(x in notes[0]["content"] for x in ("우유", "땅콩", "달걀", "새우"))

    # 6(b): 아빠와 엄마가 같은 말('복숭아도')을 쓰면 각자 화면에 확인 카드가 생겨, 아빠가 버려도 엄마가 기억할 수 있어요
    req_dad = _make_request(memory_backend, "[TEST] 복숭아도 못 먹어요", requester_id=seed.PARENT_OTHER)
    req_mom = _make_request(memory_backend, "[TEST] 복숭아도 못 먹어요", requester_id=seed.PARENT)
    peach = [dict(kind="care_note", content="복숭아", structured=dict(category="알레르기", added=["복숭아"]))]
    _save(memory_backend, req_dad, peach)
    _save(memory_backend, req_mom, peach)
    dad_cand, = client.get(f"/api/v1/requests/{req_dad['id']}", headers=parent_other).json()["memory_candidates"]
    mom_cand, = client.get(f"/api/v1/requests/{req_mom['id']}", headers=parent).json()["memory_candidates"]
    assert client.post(f"/api/v1/memories/{dad_cand['id']}/confirm", headers=parent_other, json={"decision": "discard"}).status_code == 200
    assert client.post(f"/api/v1/memories/{mom_cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    assert "복숭아" in _confirmed_notes(memory_backend, child_id)[0]["content"]


def test_unmatched_remove_and_allergy_check_resolution_scope(client, parent, parent_other, memory_backend):
    """[TEST] 달걀/계란 이름 불일치 제거는 빼지 않고 안내하며, 검토 10번: 무관한 삭제·만료·타 보호자 확정으로 안내가 꺼지지 않아요."""
    child_id = seed.CHILD
    _add_second_guardian(memory_backend, child_id, seed.PARENT_OTHER)
    assert client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "달걀"]}).status_code == 200

    # '계란은 이제 괜찮대요' -> 등록 목록은 '달걀'이라 빼지 않고 allergy_check 안내
    req = _make_request(memory_backend, "[TEST] 계란은 이제 괜찮대요")
    _save(memory_backend, req, [dict(
        kind="care_note", content="계란 빼기",
        structured=dict(category="알레르기", removed=["계란"], removed_quote="계란은 이제 괜찮대요"),
    )])
    detail = client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()
    assert detail["memory_candidates"] == []
    assert detail["allergy_check"] is not None
    assert detail["allergy_check"]["reason"] == "unmatched_remove"
    assert "계란" in detail["allergy_check"]["message"]
    # 기존 달걀은 그대로 남아요
    assert "달걀" in _confirmed_notes(memory_backend, child_id)[0]["content"]

    # 검토 10번(a): 상관없는 낮잠 메모를 지워도 allergy_check는 꺼지지 않아요
    nap_id = _insert_memory(memory_backend, content="낮잠 전에 책을 읽어 주세요.", structured={"category": "일반"})
    assert client.delete(f"/api/v1/memories/{nap_id}", headers=parent).status_code == 204
    assert client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()["allergy_check"] is not None

    # 검토 10번(b): 다른 보호자가 다른 알레르기 후보를 확정해도 엄마의 allergy_check는 꺼지지 않아요
    dad_req = _make_request(memory_backend, "[TEST] 키위도 못 먹어요", requester_id=seed.PARENT_OTHER)
    _save(memory_backend, dad_req, [dict(kind="care_note", content="키위", structured=dict(category="알레르기", added=["키위"]))])
    dad_cand, = client.get(f"/api/v1/requests/{dad_req['id']}", headers=parent_other).json()["memory_candidates"]
    assert client.post(f"/api/v1/memories/{dad_cand['id']}/confirm", headers=parent_other, json={"decision": "remember"}).status_code == 200
    assert client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()["allergy_check"] is not None

    # 보호자가 직접 편집으로 고치면 그때 안내가 사라져요
    assert client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "키위"]}).status_code == 200
    assert client.get(f"/api/v1/requests/{req['id']}", headers=parent).json().get("allergy_check") is None


def test_predeploy_non_allergy_pending_replaces_cannot_supersede_allergy_and_clear_all_guards_new_item(
    client, parent, memory_backend
):
    """[TEST] 검토 8번: 배포 전 쌓인 일반 대기 후보가 알레르기 행을 replaces로 가리켜도 확정 때 대체 못 해요. clear_all 중 새 품목이 늘면 409."""
    child_id = seed.CHILD
    first = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]}).json()
    allergy_id = first["memory_id"]

    # 검토 8번: 배포 전에 이미 DB에 쌓여 있던 비알레르기 대기 후보(replaces=allergy_id)
    stale_pending = _insert_memory(
        memory_backend, content="간식은 조금만 주세요.",
        structured={"category": None, "replaces": allergy_id}, confirm_status="pending",
    )
    assert client.post(f"/api/v1/memories/{stale_pending}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    notes = _confirmed_notes(memory_backend, child_id)
    assert any(n["id"] == allergy_id and "우유" in n["content"] and "땅콩" in n["content"] for n in notes)

    # clear_all 대기 중에 새 알레르기(달걀)가 더해지면 낡은 clear_all 확정은 409로 막아요
    req_clear = _make_request(memory_backend, "[TEST] 이제 알레르기 다 나았대요")
    _save(memory_backend, req_clear, [dict(
        kind="care_note", content="알레르기 해제",
        structured=dict(category="알레르기", clear_all=True, removed_quote="이제 알레르기 다 나았대요"),
    )])
    clear_cand, = client.get(f"/api/v1/requests/{req_clear['id']}", headers=parent).json()["memory_candidates"]
    assert client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩", "달걀"]}).status_code == 200
    assert client.post(f"/api/v1/memories/{clear_cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 409
    assert any("달걀" in n["content"] for n in _confirmed_notes(memory_backend, child_id))


def test_sibling_name_in_allergy_message_does_not_overwrite_and_warns_parent(client, parent, memory_backend):
    """[TEST] 형제 이름이 섞인 알레르기 글은 자동 저장하지 않고 확인 안내만 남겨요."""
    child_id = seed.CHILD
    other_name = seed.CHILDREN[1]["display_name"]
    assert client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유"]}).status_code == 200
    req = _make_request(memory_backend, f"[TEST] {seed.CHILDREN[0]['display_name']}는 달걀도 못 먹고 {other_name}는 땅콩 알레르기가 있어요")
    _save(memory_backend, req, [dict(
        kind="care_note", content="달걀 알레르기가 있어요.",
        structured=dict(category="알레르기", added=["달걀"]),
    )])
    notes = _confirmed_notes(memory_backend, child_id)
    assert len(notes) == 1 and "우유" in notes[0]["content"] and "달걀" not in notes[0]["content"]
    detail = client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()
    assert detail["memory_candidates"] == []
    assert detail["allergy_check"]["reason"] == "other_child"
