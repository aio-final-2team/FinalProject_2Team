"""[TEST] PostgreSQL에서 AI에 알레르기 미전송(#5)·코드 합치기·분류 경로 확정(#7)·옛 메모 보존(#1·#9)·동시성(#6)·식단/담임/AI 연동을 확인해요."""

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


def test_db_ai_never_receives_registered_allergies_and_code_merges_end_to_end(db_client, monkeypatch, ai_draft):
    """[TEST] 검토 5번: AI에 등록된 알레르기를 전혀 보내지 않고(existing_allergies 없음, existing에도 알레르기 없음), 코드가 확정 순간 합쳐요."""
    parent = _login(db_client, "parent01")
    teacher = _login(db_client, "teacher01")
    child_id = seed.CHILD

    # 1. 직접 편집으로 우유·땅콩 등록
    put = db_client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]})
    assert put.status_code == 200, put.text
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 2. 보호자가 '달걀도 못 먹어요' 문의 -> AI 입력에 existing_allergies도, existing 안의 우유/땅콩도 없어야 해요
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    seen_payloads = []

    def fake_add(system, user):
        payload = json.loads(user)
        seen_payloads.append(payload)
        return {"candidates": [dict(
            kind="care_note",
            content="달걀을 추가해 주세요.",
            structured=dict(category="알레르기", added=["달걀"]),
            replaces=None,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_add))
    card, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요")
    approve(db_client, card, "approve")

    assert len(seen_payloads) == 1
    assert "existing_allergies" not in seen_payloads[0]
    assert seen_payloads[0]["existing"] == []
    assert "우유" not in json.dumps(seen_payloads[0], ensure_ascii=False)
    assert "땅콩" not in json.dumps(seen_payloads[0], ensure_ascii=False)

    detail = db_client.get(f"/api/v1/requests/{card['request_id']}", headers=parent).json()
    cand, = detail["memory_candidates"]
    assert cand["category"] == "알레르기"
    assert cand["items"] == ["우유", "땅콩", "달걀"]
    assert cand["existing_items"] == ["우유", "땅콩"]

    # 확인 전에는 기존 우유·땅콩만 활성
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["땅콩", "우유"]

    # 확인 뒤에는 우유·땅콩·달걀 셋이 담임·식단·교직원 AI에 모두 반영
    assert db_client.post(f"/api/v1/memories/{cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "땅콩", "우유"]
        notes = memories.load_allergy_notes(conn, seed.ORG, child_id, seed.TEACHER)
        assert len(notes) == 1 and all(x in notes[0] for x in ("우유", "땅콩", "달걀"))
    kids = daily_notes.classroom_children(users.get_user(seed.TEACHER), seed.CLASS_STAR, care=True)["items"]
    own = next(k for k in kids if k["id"] == child_id)
    assert len(own["care_notes"]) == 1 and own["care_notes"][0]["category"] == "알레르기"
    assert all(x in own["care_notes"][0]["content"] for x in ("우유", "땅콩", "달걀"))

    class AllergyToolModel:
        def json(self, system, user):
            return {"calls": [{"tool": "open_task", "args": {"task": "allergy"}}], "done": True}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_a, **_kw: AllergyToolModel())
    asked = staff_ask.ask(users.get_user(seed.TEACHER), "알레르기 메모", AllergyToolModel(), AllergyToolModel())
    assert all(x in asked["answer"] for x in ("우유", "땅콩", "달걀"))

    # 3. 하나만 빼기('땅콩은 이제 괜찮대요')
    def fake_remove(system, user):
        payload = json.loads(user)
        assert "existing_allergies" not in payload and payload["existing"] == []
        return {"candidates": [dict(
            kind="care_note",
            content="땅콩은 이제 괜찮대요",
            structured=dict(category="알레르기", removed=["땅콩"], removed_quote="땅콩은 이제 괜찮대요"),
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
        return {"candidates": [dict(
            kind="care_note", content="알레르기 해제",
            structured=dict(category="알레르기", clear_all=True, removed_quote="이제 알레르기 다 나았대요"),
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

    assert db_client.put(f"/api/v1/children/{child_id}/allergies", headers=teacher, json={"items": ["우유"]}).status_code == 403


def test_db_unclassified_then_classified_allergy_merges_without_409(db_client, monkeypatch, ai_draft):
    """[TEST] 검토 7번: AI가 category를 빼먹고 내어 뒤 분류에서 알레르기가 된 후보도 기존 알레르기와 409 없이 합쳐져요."""
    parent = _login(db_client, "parent01")
    child_id = seed.CHILD
    assert db_client.put(f"/api/v1/children/{child_id}/allergies", headers=parent, json={"items": ["우유", "땅콩"]}).status_code == 200

    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")

    def fake_model(system, user):
        payload = json.loads(user)
        if "care_note" in payload:  # classify_care_note 호출
            return {"category": "알레르기", "items": ["달걀"]}
        return {"candidates": [dict(kind="care_note", content="달걀도 못 먹어요", structured={})]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **kw: SimpleNamespace(json=fake_model))
    card, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요")
    approve(db_client, card, "approve")
    cand, = db_client.get(f"/api/v1/requests/{card['request_id']}", headers=parent).json()["memory_candidates"]
    assert cand["items"] == ["우유", "땅콩", "달걀"]
    assert db_client.post(f"/api/v1/memories/{cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "땅콩", "우유"]


def test_db_legacy_notes_preserved_and_review_rejection_and_ai_failure_keep_existing(db_client, monkeypatch, ai_draft):
    """[TEST] 검토 1·9·13번: 품목 미정·추가 본문 옛 메모는 옆에 그대로 남고, 재확인 탈락·AI 실패 시 기존 알레르기를 지켜요."""
    parent = _login(db_client, "parent01")
    child_id = seed.CHILD
    with transaction() as conn:
        old_unknown = conn.scalar(text("""
            INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,confirmed_at)
            VALUES (:org,:owner,:child,'care_note','견과류는 호두까지 조심해 주세요.',
                    CAST(:data AS jsonb),'confirmed',now()) RETURNING id
        """), {"org": seed.ORG, "owner": seed.PARENT, "child": child_id,
               "data": json.dumps({"category": "알레르기", "items": None})})
        old_partial = conn.scalar(text("""
            INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,confirmed_at)
            VALUES (:org,:owner,:child,'care_note','우유, 땅콩, 메밀 알레르기가 있어요.',
                    CAST(:data AS jsonb),'confirmed',now()) RETURNING id
        """), {"org": seed.ORG, "owner": seed.PARENT, "child": child_id,
               "data": json.dumps({"category": "알레르기", "items": ["우유", "땅콩"]})})

    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")

    # 달걀 추가 확정 시 옛 메모 두 건은 대체되지 않고 옆에 그대로 남아요(#1, #9)
    def fake_add(system, user):
        return {"candidates": [dict(
            kind="care_note", content="달걀도 못 먹어요",
            structured=dict(category="알레르기", added=["달걀"]), replaces=old_unknown,
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_add))
    card, _, _ = create_card(db_client, "[TEST] 달걀도 못 먹어요")
    approve(db_client, card, "approve")
    cand, = db_client.get(f"/api/v1/requests/{card['request_id']}", headers=parent).json()["memory_candidates"]
    assert db_client.post(f"/api/v1/memories/{cand['id']}/confirm", headers=parent, json={"decision": "remember"}).status_code == 200
    with transaction() as conn:
        active = memories.load_allergy_notes(conn, seed.ORG, child_id, seed.TEACHER)
        assert "견과류는 호두까지 조심해 주세요." in active
        assert "우유, 땅콩, 메밀 알레르기가 있어요." in active
        assert "달걀 알레르기가 있어요." in active
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "땅콩", "우유"]

    # 검토 13번: 재확인(safe_candidate)이 실패하면 allergy_check 안내를 남겨요
    def fake_review_fail(system, user):
        payload = json.loads(user)
        if "candidate" in payload:
            return {"unsafe": True, "scope_kept": True}
        return {"candidates": [dict(
            kind="care_note", content="키위 알레르기",
            structured=dict(category="알레르기", added=["키위"]),
        )]}

    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: SimpleNamespace(json=fake_review_fail))
    card_rev, _, _ = create_card(db_client, "[TEST] 소아과 검사에서 키위 알레르기가 나왔어요")
    approve(db_client, card_rev, "approve")
    detail_rev = db_client.get(f"/api/v1/requests/{card_rev['request_id']}", headers=parent).json()
    assert detail_rev["memory_candidates"] == []
    assert detail_rev["allergy_check"] is not None
    assert detail_rev["allergy_check"]["reason"] == "ambiguous"

    # 메인 AI 실패 -> tool_failed 기록, 기존 알레르기 보존
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role: (_ for _ in ()).throw(RuntimeError("[TEST] boom")))
    card_fail, _, _ = create_card(db_client, "[TEST] 새우도 못 먹어요")
    approve(db_client, card_fail, "approve")
    with transaction() as conn:
        assert memories.classroom_allergy_items(conn, seed.ORG, seed.CLASS_STAR) == ["달걀", "땅콩", "우유"]
        assert conn.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'")) >= 1
        assert old_partial is not None
