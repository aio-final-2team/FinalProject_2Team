"""[TEST] 팀 서버의 intake → entry → 카드 HTTP 경로로 위험 까닭과 보호자 경계를 확인한다."""

import json
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents.llm import OpenAIModel
from app.core import config, jobs, users
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands, supervisor
from tests.integration.db.test_cards import BASE, auth

BODY = "[TEST] 오늘 있었던 일을 확인해 주세요."
REASON = "[TEST] 확인할 위협이 있어요 010-1234-5678\n" + "가" * 100
MASKED = ("[TEST] 확인할 위협이 있어요 [전화번호] " + "가" * 100)[:80]
NORMAL = dict(topic_key="other", urgency="normal", risk_level="normal", intent="ask", child_info=None,
              out_of_scope_kind=None)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="api"))
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)


def model(monkeypatch, proposal):
    def call(self, system, user):
        assert self.role == "SUPERVISOR", "[TEST] 감독 외 실제 AI 호출 금지"
        if "lines" in json.loads(user):
            return json.dumps({"yes": True})
        return json.dumps(proposal, ensure_ascii=False)

    monkeypatch.setattr(OpenAIModel, "_call", call)


def intake(engine, kind="inquiry", body=BODY):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), design="a", type=kind,
                                 child_id=seed.CHILD, body=body, client_request_id=str(uuid4()), trace_id="[TEST] urgent")
        root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NULL"), dict(rid=req["id"]))
    return req["id"], root


def cards(client, engine, rid, expected, *, kind=None, summary=None):
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id,kind FROM cards WHERE request_id=:rid ORDER BY created_at,id"), dict(rid=rid)).all()
        reviews = conn.execute(text("SELECT kind,payload FROM agent_reviews WHERE incident_id=:rid"), dict(rid=rid)).all()
        events = conn.scalars(text("SELECT detail FROM events WHERE request_id=:rid"), dict(rid=rid)).all()
        stored = conn.scalar(text("SELECT risk_reason FROM requests WHERE id=:rid"), dict(rid=rid))
        notifications = conn.execute(text("SELECT title,body FROM notifications WHERE request_id=:rid AND recipient_id=:parent"),
                                     dict(rid=rid, parent=seed.PARENT)).all()
    selected = [r for r in rows if kind is None or r.kind == kind]
    assert selected, "[TEST] 해당 카드가 있어야 함"
    for row in selected:
        response = client.get(f"{BASE}/cards/{row.id}", headers=auth(seed.DIRECTOR))
        assert response.status_code == 200, response.text
        draft = response.json()["card"]["draft"]
        assert draft["risk_reason"] == expected
        if summary:
            assert draft["summary"] == summary
    assert any(r.payload.get("risk_reason") == expected for r in reviews)
    assert REASON not in str((events, stored)) and "[TEST] 확인할 위협" not in str((events, stored))
    assert "010-1234" not in str((events, stored, reviews))
    parent = client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT))
    assert parent.status_code == 200, parent.text
    assert "risk_reason" not in parent.text and expected not in parent.text
    assert expected not in str(notifications) and "risk_reason" not in str(notifications)
    return rows


@pytest.mark.parametrize("source", ["ai", "category", "harm"])
def test_urgent_card_reason(db_client, seeded_db, monkeypatch, source):
    proposal = dict(NORMAL, risk_level="urgent", risk_category="staff_attack")
    if source == "ai":
        proposal["risk_reason"] = REASON
    elif source == "harm":
        proposal = NORMAL
    model(monkeypatch, proposal)
    if source == "harm":
        monkeypatch.delenv("LLM_MODEL_SUPERVISOR")
    rid, root = intake(seeded_db, body="[TEST] 아이가 다쳤어요" if source == "harm" else BODY)
    entry.run_dispatch(root)
    expected = MASKED if source == "ai" else (supervisor.CHILD_HARM_REASON if source == "harm"
                                              else supervisor.RISK_REASON_DEFAULTS["staff_attack"])
    cards(db_client, seeded_db, rid, expected, kind="director_report", summary="긴급")


@pytest.mark.parametrize("second", ["전화로 상담해주세요.", "아이가 다쳤어요. 전화로 상담해주세요."])
def test_only_one_item_is_urgent(db_client, seeded_db, monkeypatch, second):
    first = "[TEST] 준비물은 뭐예요?"
    model(monkeypatch, dict(NORMAL, items=[dict(NORMAL, work_type="inquiry", quote=first),
        dict(NORMAL, work_type="consultation", quote=second, risk_level="urgent",
             risk_category="staff_attack", risk_reason=REASON)]))
    rid, root = intake(seeded_db, body=first + " " + second)
    entry.run_dispatch(root)
    cards(db_client, seeded_db, rid, MASKED, kind="director_report", summary="긴급")


@pytest.mark.parametrize("kind,fee", [("inquiry", False), ("consultation", False), ("consultation", True)])
def test_uncertain_reply_consultation_and_fee_report(db_client, seeded_db, monkeypatch, kind, fee):
    fields = dict(NORMAL, risk_level="uncertain", risk_reason=REASON)
    if fee:
        fields.update(topic_key="fee", out_of_scope_kind="payment")
        fields["items"] = [dict(fields, work_type=kind, quote=BODY)]
    model(monkeypatch, fields)
    rid, root = intake(seeded_db, kind)
    entry.run_dispatch(root)
    cards(db_client, seeded_db, rid, MASKED)


@pytest.mark.parametrize("level,mode", [("urgent", "retry"), ("uncertain", "retry"),
                                          ("urgent", "handoff"), ("uncertain", "failure")])
def test_saved_flags_retry_and_handoff(db_client, seeded_db, monkeypatch, level, mode):
    fields = dict(NORMAL, risk_level=level, risk_category="staff_attack", risk_reason=REASON,
                  out_of_scope_kind="payment", topic_key="fee")
    model(monkeypatch, dict(fields, items=[dict(fields, work_type="inquiry", quote=BODY)]))
    rid, root = intake(seeded_db)
    run = entry.run_dispatch
    with monkeypatch.context() as patch:
        patch.setattr(entry, "run_dispatch", lambda *a, **kw: None)
        patch.setattr(entry._Run, "claim", lambda *a: None)
        run(root)
    with seeded_db.connect() as conn:
        keys = conn.scalars(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NOT NULL"), dict(rid=rid)).all()
        flags = conn.scalars(text("SELECT detail->'flags' FROM events WHERE request_id=:rid AND detail ? 'flags'"), dict(rid=rid)).all()
    assert keys and all("risk_reason" not in flag for flag in flags)
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid"), dict(rid=rid))
    if mode == "failure":
        def failed(*args):
            raise RuntimeError("[TEST] AI 장애")
        monkeypatch.setattr(entry._Run, "execute", failed)
    for key in keys:
        run(key, handoff=mode == "handoff")
    expected = supervisor.RISK_REASON_DEFAULTS["staff_attack"]
    cards(db_client, seeded_db, rid, expected)


def test_appended_parent_message_reclassifies_reason(db_client, seeded_db, monkeypatch):
    from app import backend

    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    model(monkeypatch, NORMAL)
    rid, root = intake(seeded_db)
    entry.run_dispatch(root)
    model(monkeypatch, dict(NORMAL, risk_level="urgent", risk_category="staff_attack", risk_reason=REASON))
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                              json={"body": "[TEST] 새로 알게 된 일이 있어요."})
    assert response.status_code == 201, response.text
    cards(db_client, seeded_db, rid, MASKED, kind="director_report")
