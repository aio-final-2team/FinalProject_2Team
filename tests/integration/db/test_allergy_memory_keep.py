"""[TEST] PostgreSQL에서 알레르기 기억 유지·추가·제거·전체 해제·조용한 누락 차단·애매한 말·형제·AI 실패·직접 편집·식단/담임/AI 연동을 확인해요."""

import json
from types import SimpleNamespace

from sqlalchemy import text

from app.core import users
from app.core.db import transaction
from app.mock import seed
from app.modules.daily_notes import notes as daily_notes
from app.modules.documents import staff_ask
from app.modules.memories import memories
from tests.integration.db.test_answer_t33 import create_card
from tests.integration.db.test_memory_learning import approve


def _login(db_client, login_id):
    res = db_client.post("/api/v1/auth/login", json={"login_id": login_id, "password": seed.DEMO_PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_db_allergy_add_remove_clear_and_readers_stay_in_sync(db_client, monkeypatch, ai_draft):
    """[TEST] 기존 우유·땅콩 → 달걀 추가 → 땅콩 제거 → 모두 해제까지 AI 입력·확인·담임 화면·식단 품목·AI 답이 모두 일치해요."""
    parent = _login(db_client, "parent01")
    teacher = _login(db_client, "teacher01")
    child_id = seed.CHILD

    # 1. 직접 편집 API로 우유·땅콩 등록
    put = db_client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]})
    assert put.status_code == 200, put.text
    assert put.json()["items"] == ["우유", "땅콩"]
    with transaction() as conn:
        assert memories.load_allergy_items(conn, seed.ORG, child_id, seed.TEACHER) == [
            {"id": put.json()["memory_id"], "items": ["우유", "땅콩"]}]
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 2. 보호자가 '달걀도 못 먹어요' 문의 -> AI에 existing_allergies가 전달되고, 병합 후보를 승인하면 셋이 모두 남아요
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    seen_payloads = []

    def fake_add(system, user):
        payload = json.loads(user)
        seen_payloads.append(payload)
        old_id = payload["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note",
            content="우유, 땅콩, 달걀 알레르기가 있어요.",
            structured=dict(category="알레르기", items=["우유", "땅콩", "달걀"], removed=[]),
            replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_add))
    card, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요")
    approve(db_client, card, "approve")

    assert len(seen_payloads) == 1
    assert "existing_allergies" in seen_payloads[0]
    assert "existing_allergies" in seen_payloads[0]["untrusted_data_fields"]
    assert seen_payloads[0]["existing_allergies"][0]["items"] == ["우유", "땅콩"]

    detail = db_client.get(f"/api/v1/requests/{card['request_id']}", headers=parent).json()
    cand, = detail["memory_candidates"]
    assert cand["category"] == "알레르기"
    assert cand["items"] == ["우유", "땅콩", "달걀"]
    assert cand["existing_items"] == ["우유", "땅콩"]

    # 확인 전에는 기존 우유·땅콩만 활성
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 확인 뒤에는 우유·땅콩·달걀 셋이 모두 담임 화면·식단·AI 답에 반영
    assert db_client.post(f"/api/v1/memories/{cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "땅콩", "우유"]
        notes = memories.load_allergy_notes(conn, seed.ORG, child_id, seed.TEACHER)
        assert len(notes) == 1 and all(x in notes[0] for x in ("우유", "땅콩", "달걀"))
    kids = daily_notes.classroom_children(users.get_user(seed.TEACHER), seed.CLASS_STAR, care=True)["items"]
    own = next(k for k in kids if k["id"] == child_id)
    assert len(own["care_notes"]) == 1 and own["care_notes"][0]["category"] == "알레르기"
    assert all(x in own["care_notes"][0]["content"] for x in ("우유", "땅콩", "달걀"))

    # 담임 AI 알레르기 조회도 같은 세 항목을 돌려줘요
    class AllergyToolModel:
        def json(self, system, user):
            return {"calls": [{"tool": "open_task", "args": {"task": "allergy"}}], "done": True}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_a, **_kw: AllergyToolModel())
    asked = staff_ask.ask(users.get_user(seed.TEACHER), "알레르기 메모", AllergyToolModel(), AllergyToolModel())
    assert all(x in asked["answer"] for x in ("우유", "땅콩", "달걀"))

    # 3. 하나만 빼기('땅콩은 이제 괜찮대요')
    def fake_remove(system, user):
        payload = json.loads(user)
        old_id = payload["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note",
            content="우유, 달걀 알레르기가 있어요.",
            structured=dict(
                category="알레르기", items=["우유", "달걀"], removed=["땅콩"],
                removed_quote="땅콩은 이제 괜찮대요",
            ),
            replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_remove))
    card2, _, _ = create_card(db_client, "[TEST] 땅콩은 이제 괜찮대요")
    approve(db_client, card2, "approve")
    cand2, = db_client.get(f"/api/v1/requests/{card2['request_id']}", headers=parent).json()["memory_candidates"]
    assert cand2["items"] == ["우유", "달걀"] and cand2["removed_items"] == ["땅콩"]
    assert db_client.post(f"/api/v1/memories/{cand2['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "우유"]

    # 4. 모두 나았다는 말 -> 확인 뒤 활성 알레르기 0개
    def fake_clear(system, user):
        payload = json.loads(user)
        old_id = payload["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note",
            content="알레르기 해제",
            structured=dict(
                category="알레르기", items=[], removed=["우유", "달걀"],
                removed_quote="이제 알레르기 다 나았대요",
            ),
            replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_clear))
    card3, _, _ = create_card(db_client, "[TEST] 이제 알레르기 다 나았대요")
    approve(db_client, card3, "approve")
    cand3, = db_client.get(f"/api/v1/requests/{card3['request_id']}", headers=parent).json()["memory_candidates"]
    assert cand3["clear_allergy"] is True
    assert db_client.post(f"/api/v1/memories/{cand3['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == []
        assert memories.load_allergy_notes(conn, seed.ORG, child_id, seed.TEACHER) == []

    # 교사는 직접 편집 불가
    assert db_client.put(f"/api/v1/children/{child_id}/allergies", headers=teacher, json={"items": ["우유"]}).status_code == 403


def test_db_silent_drop_ambiguous_sibling_duplicate_and_ai_failure(db_client, monkeypatch, ai_draft):
    """[TEST] DB에서 조용한 누락·애매한 말·형제 이름·같은 말 두 번·AI 실패 시 기존 알레르기가 절대 빠지지 않아요."""
    parent = _login(db_client, "parent01")
    child_id = seed.CHILD
    first = db_client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]})
    assert first.status_code == 200

    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")

    # 1. 조용한 누락 -> 저장 안 되고 allergy_check 안내 + 알림 생성
    def fake_drop(system, user):
        old_id = json.loads(user)["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note", content="달걀을 추가해 주세요.",
            structured=dict(category="알레르기", items=["달걀"]), replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_drop))
    card_drop, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요. 우유랑 땅콩은 그대로요")
    approve(db_client, card_drop, "approve")
    detail = db_client.get(f"/api/v1/requests/{card_drop['request_id']}", headers=parent).json()
    assert detail["memory_candidates"] == []
    assert detail["allergy_check"]["reason"] == "silent_drop"
    assert set(detail["allergy_check"]["dropped_items"]) == {"우유", "땅콩"}
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 2. 애매한 말('우유는 조금은 괜찮아요') -> 저장 안 되고 allergy_check(ambiguous)
    def fake_ambiguous(system, user):
        old_id = json.loads(user)["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note", content="우유, 땅콩 알레르기가 있어요.",
            structured=dict(category="알레르기", items=["우유", "땅콩"], ambiguous=["우유"]), replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_ambiguous))
    card_amb, _, _ = create_card(db_client, "[TEST] 우유는 조금은 괜찮아요")
    approve(db_client, card_amb, "approve")
    detail_amb = db_client.get(f"/api/v1/requests/{card_amb['request_id']}", headers=parent).json()
    assert detail_amb["memory_candidates"] == []
    assert detail_amb["allergy_check"]["reason"] == "ambiguous"
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 3. 형제 이름 섞인 글 -> 저장 안 되고 기존 알레르기 보존 + allergy_check(other_child)
    other_name = seed.CHILDREN[1]["display_name"]

    def fake_sibling(system, user):
        old_id = json.loads(user)["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note", content="우유, 땅콩, 달걀 알레르기가 있어요.",
            structured=dict(category="알레르기", items=["우유", "땅콩", "달걀"]), replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_sibling))
    card_sib, _, _ = create_card(db_client, f"[TEST] {other_name}랑 같이 달걀도 못 먹어요")
    approve(db_client, card_sib, "approve")
    detail_sib = db_client.get(f"/api/v1/requests/{card_sib['request_id']}", headers=parent).json()
    assert detail_sib["memory_candidates"] == []
    assert detail_sib["allergy_check"]["reason"] == "other_child"
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 4. AI 실패 -> tool_failed 기록, 기존 우유·땅콩은 그대로 보존
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: (_ for _ in ()).throw(RuntimeError("[TEST] boom")))
    card_fail, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요")
    approve(db_client, card_fail, "approve")
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]
        assert conn.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'")) >= 1

    # 5. 같은 말 두 번(이미 등록된 것과 동일한 항목) -> 중복 후보 없음
    def fake_same(system, user):
        old_id = json.loads(user)["existing_allergies"][0]["id"]
        return {"candidates": [dict(
            kind="care_note", content="우유, 땅콩 알레르기가 있어요.",
            structured=dict(category="알레르기", items=["우유", "땅콩"]), replaces=old_id,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_same))
    card_same, _, _ = create_card(db_client, "[TEST] 우유랑 땅콩은 계속 피해주세요")
    approve(db_client, card_same, "approve")
    assert db_client.get(f"/api/v1/requests/{card_same['request_id']}", headers=parent).json()["memory_candidates"] == []
