"""[TEST] 모의 백엔드에서 알레르기 직접 편집 API, 조용한 누락 안내, 중복·형제·전체 해제·충돌 보호를 확인해요."""

from app import backend
from app.mock import seed, store


def _req(body, child_idx=0, requester_id=None):
    child = seed.CHILDREN[child_idx]
    return dict(
        id=seed.DEMO_NOTE_REQUESTS[0]["id"],
        org_id=seed.ORG,
        requester_id=requester_id or seed.PARENT,
        child_id=child["id"],
        body=body,
    )


def _names():
    return [c["display_name"] for c in seed.CHILDREN]


def test_direct_allergy_edit_api_crud_scope_and_validation(client, parent, parent_other, teacher):
    """[TEST] 보호자 직접 알레르기 편집 API(PUT /children/{id}/allergies): 추가·수정·전체 삭제·권한·유효성 검사."""
    child_id = seed.CHILDREN[0]["id"]
    path = f"/api/v1/children/{child_id}/allergies"

    assert client.put(path, headers=teacher, json={"items": ["우유"]}).status_code == 403
    assert client.put(path, headers=parent_other, json={"items": ["우유"]}).status_code == 404

    # 등록
    res = client.put(path, headers=parent, json={"items": ["우유", "땅콩"]})
    assert res.status_code == 200, res.text
    assert res.json()["items"] == ["우유", "땅콩"]
    assert "우유" in res.json()["content"] and "땅콩" in res.json()["content"]

    # 하나 더하기 -> 이전 행은 superseded 되고 담임 화면에는 최신 한 줄만 보여요
    res2 = client.put(path, headers=parent, json={"items": ["우유", "땅콩", "달걀"]})
    assert res2.status_code == 200
    assert res2.json()["items"] == ["우유", "땅콩", "달걀"]
    notes = backend.memories.classroom_care_notes(seed.ORG, {child_id})[child_id]
    assert len(notes) == 1 and notes[0]["category"] == "알레르기"
    assert all(food in notes[0]["content"] for food in ("우유", "땅콩", "달걀"))

    # 모두 지우기 -> 담임 화면에서도 사라짐
    res3 = client.put(path, headers=parent, json={"items": []})
    assert res3.status_code == 200 and res3.json()["items"] == []
    assert backend.memories.classroom_care_notes(seed.ORG, {child_id}) == {}

    # 잘못된 입력(공백만, 전화번호, 아이 이름)은 422
    assert client.put(path, headers=parent, json={"items": ["   "]}).status_code == 422
    assert client.put(path, headers=parent, json={"items": ["010-1234-5678"]}).status_code == 422
    assert client.put(path, headers=parent, json={"items": [seed.CHILDREN[0]["display_name"]]}).status_code == 422


def test_silent_drop_shows_allergy_check_on_request_and_clears_after_direct_edit(client, parent):
    """[TEST] 조용한 누락이 생기면 저장하지 않고 요청 상세에 확인 안내를 띄우고, 직접 고치면 안내가 사라져요."""
    child_id = seed.CHILDREN[0]["id"]
    first = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]})
    assert first.status_code == 200
    old_id = first.json()["memory_id"]

    req = _req("[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요")
    backend.memories.save_parent_candidates(
        req,
        [dict(kind="care_note", content="달걀을 추가해 주세요.", structured=dict(category="알레르기", items=["달걀"]), replaces=old_id)],
        _names(),
        existing=[dict(id=old_id, kind="care_note", content=first.json()["content"],
                       structured=dict(category="알레르기", items=["우유", "땅콩"]))],
    )

    # 기존 알레르기는 그대로 남아 있고 새 pending 후보는 저장되지 않음
    notes = backend.memories.classroom_care_notes(seed.ORG, {child_id})[child_id]
    assert len(notes) == 1 and "우유" in notes[0]["content"] and "땅콩" in notes[0]["content"]
    detail = client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()
    assert detail["memory_candidates"] == []
    assert detail["allergy_check"] is not None
    assert detail["allergy_check"]["reason"] == "silent_drop"
    assert set(detail["allergy_check"]["dropped_items"]) == {"우유", "땅콩"}

    # 보호자가 직접 고치면 안내가 사라져요
    fixed = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩", "달걀"]})
    assert fixed.status_code == 200
    after = client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()
    assert after["allergy_check"] is None


def test_confirm_add_remove_clear_duplicate_and_stale_conflict(client, parent):
    """[TEST] 추가·제거·전체 해제·중복 방지·중간 수정 뒤 낡은 후보 확정 차단(409)을 확인해요."""
    child_id = seed.CHILDREN[0]["id"]
    first = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]}).json()
    existing = [dict(id=first["memory_id"], kind="care_note", content=first["content"],
                     structured=dict(category="알레르기", items=["우유", "땅콩"]))]

    # 같은 말을 두 번(동일 항목 반복) -> 새 pending 후보 안 만듦
    req = _req("[TEST] 우유랑 땅콩은 계속 피해주세요")
    backend.memories.save_parent_candidates(
        req,
        [dict(kind="care_note", content="우유, 땅콩 알레르기가 있어요.",
              structured=dict(category="알레르기", items=["우유", "땅콩"]), replaces=first["memory_id"])],
        _names(), existing=existing,
    )
    assert client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()["memory_candidates"] == []

    # 하나 더하기를 두 번 보내도 pending 후보는 1개만
    req_add = _req("[TEST] 달걀도 못 먹어요")
    cand_add = dict(kind="care_note", content="달걀, 우유, 땅콩 알레르기가 있어요.",
                    structured=dict(category="알레르기", items=["달걀", "우유", "땅콩"]), replaces=first["memory_id"])
    backend.memories.save_parent_candidates(req_add, [cand_add], _names(), existing=existing)
    backend.memories.save_parent_candidates(req_add, [cand_add], _names(), existing=existing)
    cands = client.get(f"/api/v1/requests/{req_add['id']}", headers=parent).json()["memory_candidates"]
    assert len(cands) == 1
    assert cands[0]["category"] == "알레르기"
    assert cands[0]["items"] == ["우유", "땅콩", "달걀"]
    assert cands[0]["existing_items"] == ["우유", "땅콩"]

    # 확정 전 직접 수정이 먼저 일어나면 낡은 후보는 supersede 되어 409
    edited = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩", "복숭아"]}).json()
    assert client.post(f"/api/v1/memories/{cands[0]['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 409

    # 전체 해제 후보 확정 시 기존 알레르기 모두 제거되고 활성 메모 0개
    existing2 = [dict(id=edited["memory_id"], kind="care_note", content=edited["content"],
                      structured=dict(category="알레르기", items=["우유", "땅콩", "복숭아"]))]
    req_clear = _req("[TEST] 이제 알레르기 다 나았대요")
    backend.memories.save_parent_candidates(
        req_clear,
        [dict(kind="care_note", content="알레르기 해제",
              structured=dict(category="알레르기", items=[], removed=["우유", "땅콩", "복숭아"],
                              removed_quote="이제 알레르기 다 나았대요"),
              replaces=edited["memory_id"])],
        _names(), existing=existing2,
    )
    clear_cand, = client.get(f"/api/v1/requests/{req_clear['id']}", headers=parent).json()["memory_candidates"]
    assert clear_cand["clear_allergy"] is True
    assert client.post(f"/api/v1/memories/{clear_cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    assert backend.memories.classroom_care_notes(seed.ORG, {child_id}) == {}


def test_sibling_name_in_allergy_message_does_not_overwrite_and_warns_parent(client, parent):
    """[TEST] 형제 이름이 섞인 알레르기 글은 자동 저장하지 않고 확인 안내만 남겨요."""
    child_id = seed.CHILDREN[0]["id"]
    other_name = seed.CHILDREN[1]["display_name"]
    first = client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유"]}).json()
    req = _req(f"[TEST] {seed.CHILDREN[0]['display_name']}는 달걀도 못 먹고 {other_name}는 땅콩 알레르기가 있어요")
    backend.memories.save_parent_candidates(
        req,
        [dict(kind="care_note", content="우유, 달걀 알레르기가 있어요.",
              structured=dict(category="알레르기", items=["우유", "달걀"]), replaces=first["memory_id"])],
        _names(),
        existing=[dict(id=first["memory_id"], kind="care_note", content=first["content"],
                       structured=dict(category="알레르기", items=["우유"]))],
    )
    # 기존 우유만 유지되고 달걀은 저장되지 않음
    notes = backend.memories.classroom_care_notes(seed.ORG, {child_id})[child_id]
    assert len(notes) == 1 and "우유" in notes[0]["content"] and "달걀" not in notes[0]["content"]
    detail = client.get(f"/api/v1/requests/{req['id']}", headers=parent).json()
    assert detail["memory_candidates"] == []
    assert detail["allergy_check"] is not None
    assert detail["allergy_check"]["reason"] == "other_child"
