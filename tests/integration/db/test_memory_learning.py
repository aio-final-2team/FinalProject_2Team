"""[TEST] 가짜 모델만 써서 커밋 뒤 학습과 다음 작성 입력을 확인해요."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from agents.graphs import daily_note
from app.core import users
from app.core.auth import issue_token
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed
from app.modules.memories import memories
from app.modules.requests import graph_agent
from app.modules.daily_notes.runner import _payload
from tests.integration.db.test_answer_t33 import create_card, setup_graph


TONE = {"kind": "tone", "content": "해요체로 짧게 안내해요."}


def approve(client, card, decision="edit_approve"):
    headers = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
    data = {"version": card["version"], "decision": decision}
    if decision == "edit_approve":
        data["edited_content"] = {"text": "[TEST] 알려 주셔서 고마워요."}
    response = client.post(f"/api/v1/cards/{card['id']}/decisions", headers=headers, json=data)
    assert response.status_code == 200, response.text
    return response


def install_memory(monkeypatch, result):
    monkeypatch.setenv("LLM_MODEL_MEMORY", "fake-memory")
    class Model:
        inputs = []
        def __init__(self, role):
            assert role == "MEMORY"
        def json(self, system, user):
            value = json.loads(user)
            if "parent_body" in value:
                return {"candidates": []}  # 같은 기억 모델이 보호자 기억도 판단해요. 이 시험은 말투만 봐요.
            self.inputs.append(value)
            # 새 연결로 봐도 이미 승인과 발송이 커밋돼 있어야 해요.
            with transaction() as connection:
                assert connection.scalar(text("SELECT count(*) FROM approvals")) >= 1
                assert connection.scalar(text("SELECT count(*) FROM request_messages WHERE body=:body"),
                                         {"body": value["edited"]}) >= 1
            if isinstance(result, Exception):
                raise result
            return result
    monkeypatch.setattr("agents.ask.OpenAIModel", Model)
    return Model


def test_edit_approve_learns_then_next_inquiry_writer_reads(db_client, seeded_db, monkeypatch, ai_draft):
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    model = install_memory(monkeypatch, {"tones": [TONE]})
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    original = card["draft"]["text"]
    assert original
    approve(db_client, card)
    assert model.inputs[0]["original"] == original
    assert model.inputs[0]["edited"] != original
    loaded = graph_agent._load_request_memory(card["request_id"])
    assert loaded == [TONE]
    setup_graph(seeded_db, monkeypatch, {"text": "", "evidence": [], "no_evidence": True})
    card, _, _ = create_card(db_client, "겨울방학 언제부터인가요?")
    from tests.integration.db.test_answer_t33 import Writer
    assert json.loads(Writer.calls[0][1])["memories"] == [TONE]
    seen = []
    class WriterModel:
        def __init__(self, role):
            pass
        def json(self, system, user):
            seen.append(json.loads(user))
            return {"text": "", "evidence": []}
    monkeypatch.setattr("agents.ask.OpenAIModel", WriterModel)
    graph_agent._write_request({"request_id": card["request_id"], "parallel": {"chunks": [], "memories": loaded}})
    assert seen[0]["memories"] == [TONE]


@pytest.mark.parametrize("reply, kept", [({"unsafe": False, "scope_kept": True}, True), ({"unsafe": True, "scope_kept": True}, False),
                                         (TimeoutError("[TEST]"), False)])
def test_only_suspect_tone_is_checked_before_saving(db_client, monkeypatch, reply, kept):
    """[TEST] 건강 단서가 있는 말투만 DB 연결 밖에서 다시 묻고, 확인 못 하면 그 후보만 남기지 않아요."""
    model = install_memory(monkeypatch, {"tones": [TONE, {"kind": "tone", "content": "약 이야기는 두 문장으로 써요."}]})
    learn, asked = model.json, []

    def answer(self, system, user):
        value = json.loads(user)
        if "candidate" not in value:
            return learn(self, system, user)
        asked.append((value["kind"], value["candidate"]))
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(model, "json", answer)
    monkeypatch.setattr(model, "__init__", lambda self, role, **options: None)
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    approve(db_client, card)
    assert asked == [("tone", "약 이야기는 두 문장으로 써요.")]
    with transaction() as connection:
        saved = set(connection.scalars(text("SELECT content FROM memories WHERE kind='tone'")))
    assert saved == {TONE["content"]} | ({"약 이야기는 두 문장으로 써요."} if kept else set())


def test_memory_disabled_does_not_fall_back_to_default(db_client, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_MEMORY", "")
    monkeypatch.setenv("LLM_MODEL_DEFAULT", "must-not-call")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *args: pytest.fail("[TEST] disabled model called"))
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    approve(db_client, card)
    assert graph_agent._load_request_memory(card["request_id"]) == []


@pytest.mark.parametrize("result", [RuntimeError("[TEST] 모델 오류"), {"tones": "오류"}, {"tones": [TONE] * 3}])
def test_model_or_format_error_keeps_approval_200(db_client, monkeypatch, result):
    install_memory(monkeypatch, result)
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    approve(db_client, card)
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM memories WHERE kind='tone'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'")) == 1
        assert connection.scalar(text("SELECT status FROM cards WHERE id=:id"), {"id": card["id"]}) == "done"


def test_daily_note_payload_and_owner_scope(db_client, monkeypatch):
    user = users.get_user(seed.TEACHER)
    other = users.get_user(seed.TEACHER_OTHER)
    with transaction() as connection:
        memories.save_tones(connection, user, {"id": None, "version": 1}, [TONE["content"]])
        memories.save_tones(connection, other, {"id": None, "version": 1},
                            ["[TEST] 다른 담임 말투"])
        org = connection.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 다른 원') RETURNING id"))
        foreign = connection.scalar(text("""INSERT INTO users(org_id,role,login_id,password_hash,display_name)
            VALUES (:org,'teacher','[TEST]foreign','unused','[TEST]담임') RETURNING id"""), {"org": org})
        memories.save_tones(connection, SimpleNamespace(org_id=org, id=foreign), {"id": None, "version": 1},
                            ["[TEST] 다른 원 말투"])
        entry = {"id": "[TEST]", "org_id": seed.ORG, "classroom_id": seed.CLASS_STAR, "author_id": seed.TEACHER,
                 "note_date": datetime.now(KST).date(), "child_memos": [], "activities": "[TEST] 놀이", "supplies": ""}
        payload = _payload(connection, entry)
    assert payload["memories"] == [TONE]
    seen = []
    model = SimpleNamespace(json=lambda system, user: seen.append(json.loads(user)) or {"child": "", "checks": []})
    daily_note.write(model, payload, payload["children"][0], [])
    daily_note.review(model, payload, payload["children"][0], [])
    assert seen[0]["memories"] == [TONE] and "memories" not in seen[1]


@pytest.fixture
def saved_draft(db_client, seeded_db, monkeypatch):
    from app.modules.documents import embedding
    from tests.integration.db.test_answer_t33 import Writer
    monkeypatch.setenv("LLM_MODEL_MEMORY", "")
    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda texts: [[1.0] + [0.0] * 1023])
    with transaction() as connection:
        chunk = connection.execute(text("SELECT id,content FROM document_chunks WHERE document_id=:id LIMIT 1"),
                                   {"id": seed.NOTICE}).mappings().one()
    setup_graph(seeded_db, monkeypatch, {"text": "[TEST] 행사는 함께 참여해요.", "no_evidence": False, "conflict": False,
                                       "evidence": [{"chunk_id": chunk["id"], "quote": chunk["content"]}]})
    # 원 자료 시드가 대역 '가상 행사 안내'를 지난 판으로 내려요. 이 시험은 그 조각을 근거로 쓰니 다시 켜요.
    with transaction() as connection:
        connection.execute(text("UPDATE documents SET status='active' WHERE id=:id"), {"id": seed.NOTICE})
    card, _, _ = create_card(db_client, "행사 안내 알려 주세요")
    approve(db_client, card, "approve")
    return card, Writer


def test_prior_answer_reaches_both_writers_but_neither_checker(db_client, saved_draft, monkeypatch):
    card, writer = saved_draft
    assert not card["draft"]["no_evidence"]
    writer.calls = []
    next_card, evidence, _ = create_card(db_client, "행사 안내 알려 주세요")
    calls = [(role, json.loads(user)) for role, user in writer.calls]
    assert {role for role, _ in calls} == {"DOCUMENT", "CHECKER"}
    prior = next(payload["prior_answer"] for role, payload in calls if role == "DOCUMENT")
    assert prior["answer"] == card["draft"]["text"]
    assert all("prior_answer" not in payload and "memories" not in payload for role, payload in calls if role == "CHECKER")
    writer.calls = []
    state = {"request_id": next_card["request_id"], "parallel": {"chunks": graph_agent._search_request(next_card["request_id"]),
                                                                "memories": [TONE]}}
    draft = graph_agent._write_request(state)["draft"]
    graph_agent._check_request({**state, "draft": draft})
    assert json.loads(writer.calls[0][1])["prior_answer"] == prior
    assert "prior_answer" not in json.loads(writer.calls[1][1])
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM saved_answer_sources")) == 1
        # 기존 card_evidence에는 지금 검사한 조각만 있고 저장 답은 추가하지 않아요.
        assert connection.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:id"), {"id": next_card["id"]}) == len(evidence)


@pytest.mark.parametrize("status", ["conflict_pending", "superseded"])
def test_document_change_invalidates_even_off_answers(db_client, saved_draft, status):
    with transaction() as connection:
        connection.execute(text("UPDATE saved_answers SET status='off'"))
        connection.execute(text("UPDATE documents SET status=:status WHERE id=:id"), {"status": status, "id": seed.NOTICE})
        row = connection.execute(text("SELECT status,invalidated_at FROM saved_answers")).one()
        assert row.status == "invalidated" and row.invalidated_at is not None


def test_embedding_failure_keeps_approval_and_lookup_falls_back(db_client, seeded_db, monkeypatch):
    from app.modules.documents import embedding
    from app.modules.memories.saved_answers import find_saved_answer
    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda texts: (_ for _ in ()).throw(RuntimeError("[TEST] embed failed")))
    monkeypatch.setenv("LLM_MODEL_MEMORY", "")
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    with transaction() as connection:
        connection.execute(text("UPDATE cards SET draft=draft || CAST(:flags AS jsonb) WHERE id=:id"),
                           {"id": card["id"], "flags": json.dumps({"no_evidence": False})})
        connection.execute(text("""INSERT INTO card_evidence(card_id,org_id,chunk_id,rank,quote)
            SELECT :card,org_id,id,1,content FROM document_chunks WHERE document_id=:doc LIMIT 1"""),
                           {"card": card["id"], "doc": seed.NOTICE})
    approve(db_client, card)
    with transaction() as connection:
        assert connection.scalar(text("SELECT count(*) FROM saved_answers")) == 0
        assert connection.scalar(text("SELECT count(*) FROM events WHERE agent_name='memory' AND action='tool_failed'")) == 1
        req = dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"), {"id": card["request_id"]}).mappings().one())
    assert find_saved_answer(req) is None


def test_active_answer_rule_reaches_answer_writer_but_slot_rule_does_not(db_client, monkeypatch):
    """[TEST] 담임이 켠 답변 규칙은 답변 AI 기억으로 가고, 상담 시간 규칙과 아직 안 켠 규칙은 안 가요."""
    with transaction() as connection:
        for code, rule_text, status in (("tone", "[TEST] 답 끝에 연락 방법을 붙여요", "active"),
                                        ("slot_unavailable", "[TEST] 상담은 14시 이후", "active"),
                                        ("privacy", "[TEST] 아직 안 켠 규칙", "proposed")):
            connection.execute(text("""
                INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
                VALUES (:org,:owner,:code,:text,CAST(:json AS jsonb),:status)
            """), {"org": seed.ORG, "owner": seed.TEACHER, "code": code, "text": rule_text,
                   "json": json.dumps({"reason_code": code}), "status": status})
    card, _, _ = create_card(db_client, "[TEST] 준비물 알려 주세요")
    assert graph_agent._load_request_memory(card["request_id"]) == [
        {"kind": "rule", "content": "[TEST] 답 끝에 연락 방법을 붙여요"}]
