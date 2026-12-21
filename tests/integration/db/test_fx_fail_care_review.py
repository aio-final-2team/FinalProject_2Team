"""[TEST] 실제 A 접수와 배정에서 돌봄 검토에 남기는 근거와 빈칸."""

from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json


from agents.graphs.dispatch import dispatch
from app.api.schemas.requests import CareUpdateIn
from app.core import db, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.daily_notes import ports
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Incident, Scope, final_check
from app.modules.requests import care, care_read, commands
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_care_read import Reader

ORG = seed.ORG
BLANK = "용량 칸을 비워 뒀어요."


def run(engine, kind, body, *, proposal=None, check=final_check, **fields):
    parent = users.get_user(seed.PARENT)
    with engine.begin() as conn:
        req, _ = commands.intake(conn, parent, type=kind, body=body, child_id=seed.CHILD, trace_id="[TEST]",
                                 design="a", client_request_id=str(uuid4()), **fields)
        rid = req["id"]
        message, = commands.messages(conn, ORG, rid)
        scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(), seed.TEACHER, seed.CHILD, seed.PARENT)
        event = Incident(ORG, rid, "request", rid, message["id"], kind, scope, "[TEST]")
        until = deadline(conn)
        claim = store.claim(conn, ORG, store.enqueue(conn, ORG, event), until)
    owners = SimpleNamespace(transaction=db.transaction, requests=commands, cards=cards, store=store,
                             notes=ports, final_check=check)
    supervisor = Reader(proposal) if proposal else None
    result, = dispatch(event, owners, claim, body=body, lease_until=until, supervisor=supervisor, parallel=False)
    if supervisor:
        assert supervisor.calls == 1
    with engine.connect() as conn:
        req = commands.get_request(conn, ORG, rid)
        assert all(m["sender_role"] == "parent" for m in commands.messages(conn, ORG, rid))
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid))
        reviews = conn.execute(pii_json('SELECT * FROM agent_reviews WHERE incident_id=:id', reads=('agent_reviews.payload',)), dict(id=rid)).mappings().all()
        held = conn.execute(pii_json("""
            SELECT code,reason,evidence FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND released_at IS NULL
        """, reads=('agent_holds.reason', 'agent_holds.evidence')), dict(id=rid)).all()
    return req, result, reviews, held


@pytest.mark.parametrize("statement,quote,hold", [
    (BLANK, BLANK, True), ("", "", False), ("", BLANK, False), (BLANK, ["없는 글"], False),
])
def test_dose_requires_review_and_only_reported_gap_holds(seeded_db, monkeypatch, statement, quote, hold):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    reader = Reader(dict(medication_time="간식 뒤", medication_name="시럽", medication_dose="5ml"))
    monkeypatch.setattr(care_read, "OpenAIModel", lambda *a, **kw: reader)
    body = f"[TEST] 간식 뒤 시럽 부탁드려요. {statement} 010-1234-5678"
    req, result, reviews, held = run(seeded_db, "medication", body, proposal={"care_gaps": {"medication_dose": quote}})
    assert req["status"] == "received" and req["missing_fields"] == ["medication_dose"]
    assert "용량" in result.needs_info[0] and "확인" in result.needs_info[0]
    review, = reviews
    assert review["kind"] == "needs_info" and review["card_id"] is None
    assert review["payload"] == {"text": result.needs_info[0], "evidence_ids": [str(req["id"])]}
    assert all(word not in str((review["payload"], held)) for word in ("시럽", "간식 뒤", "5ml", "010-", BLANK, "약 이름"))
    assert not result.reports
    assert held == ([("H8", result.needs_info[0], [str(req["id"])])] if hold else [])


@pytest.mark.parametrize("kind,fields", [
    ("medication", dict(medication_name="가루약", medication_dose="한 포", medication_time="점심 뒤")),
    ("pickup", dict(pickup_name="비공개", pickup_relation="이모", pickup_time="17:30")),
])
def test_pending_review_links_only_current_request(seeded_db, monkeypatch, kind, fields):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    req, result, reviews, held = run(seeded_db, kind, f"[TEST] {BLANK}", proposal={"care_gaps": {"medication_dose": BLANK}},
                                     **fields)
    assert req["status"] == "received" and not held and not result.reports
    review, = reviews
    payload = review["payload"]
    assert payload["evidence_ids"] == [str(req["id"])]
    assert "돌봄" in payload["text"] and "확인" in payload["text"] and "비어" not in payload["text"]
    assert all(value not in str(payload) for value in fields.values())
    if kind == "pickup":
        assert "인계" in payload["text"] and "시각" in payload["text"]


@pytest.mark.parametrize("change", ["edit", "cancel", "message", "expire"])
def test_obsolete_review_cannot_be_saved(seeded_db, monkeypatch, change):
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    parent = users.get_user(seed.PARENT)

    def before_save(event, results):
        rid = event.source_id
        if change == "edit":
            care.update(parent, rid, CareUpdateIn(version=1, medication_dose="한 포"))
        elif change == "cancel":
            care.cancel(parent, rid)
        else:
            with seeded_db.begin() as conn:
                if change == "message":
                    commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 정정합니다")
                else:
                    work, = store.list_items(conn, ORG, rid, event.input_version)
                    assert store.recover_expired(conn, ORG, work["lease_until"]) == [work["id"]]
        return results

    def execute():
        return run(seeded_db, "medication", f"[TEST] {BLANK}", check=before_save,
                   proposal={"care_gaps": {"medication_dose": BLANK}})

    if change == "expire":
        with pytest.raises(ExceptionGroup) as exc:
            execute()
        assert exc.value.subgroup(ValueError)
        with seeded_db.connect() as conn:
            assert not conn.scalar(text("SELECT count(*) FROM agent_reviews"))
            assert not conn.scalar(text("SELECT count(*) FROM agent_holds"))
    else:
        _, _, reviews, held = execute()
        assert not reviews and not held
