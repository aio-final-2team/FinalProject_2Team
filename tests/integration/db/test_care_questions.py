"""[TEST] 케어 글의 질문은 별도 요청에 남고 케어 완료 뒤에도 답할 수 있어요."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_intake import dispatches
from tests.integration.db.test_a_reply import model, run_all
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_care_day import decide as care_decide, row
from tests.integration.db.test_carry_unsplit import _start

CARE = {"pickup": "오늘 16:45에 하원할게요.", "medication": "오늘 점심에 시럽 3ml 먹여 주세요."}
QUESTION = "[TEST] 내일 준비물이 뭐예요?"


def setup_split(client, engine, monkeypatch, kind="pickup", work="inquiry", intent="ask", risk="normal", fee=False):
    question = "[TEST] 다음 주에 상담하고 싶어요." if work == "consultation" else QUESTION
    if fee:
        question = "[TEST] 다음 달 원비가 얼마예요?"
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid = _start(engine, question + " " + CARE[kind], kind)
    queued = []
    monkeypatch.setattr(entry, "run_care_soon", queued.append)
    model(monkeypatch, lambda _: dict(text="", evidence=[], no_evidence=True))
    fields = dict(risk_level="normal", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None)
    reader = SimpleNamespace(json=lambda *_: dict(fields, items=[
        dict(fields, work_type=work, quote=question, intent=intent, risk_level=risk, topic_key="fee" if fee else "other"),
        dict(fields, work_type=kind, quote=CARE[kind])]))
    with engine.connect() as conn:
        root = dispatches(conn, rid)[0]["id"]
    if risk == "urgent":
        classify = entry.holds.classification
        monkeypatch.setattr(entry.holds, "classification", lambda fields: classify(dict(fields, risk_level="urgent")))
    run_all(engine, rid, reader)
    return rid, question, queued, reader, root


@pytest.mark.parametrize("kind,work", [("pickup", "inquiry"), ("medication", "inquiry"),
                                       ("pickup", "consultation"), ("medication", "consultation"),
                                       ("pickup", "complaint")])
def test_question_becomes_one_scoped_request_without_an_extra_review(db_client, seeded_db, monkeypatch, kind, work):
    rid, question, queued, _, root = setup_split(db_client, seeded_db, monkeypatch, kind, work)
    assert len(queued) == 1
    linked = row(queued[0])
    original = row(rid)
    assert (linked["type"], linked["body"], linked["requester_id"], linked["child_id"], linked["classroom_id"]) == (
        work, question, original["requester_id"], original["child_id"], original["classroom_id"])
    assert original["type"] == kind and original["status"] == "received"
    with seeded_db.begin() as conn:
        item = next(d for d in dispatches(conn, rid) if d["work_type"] == work and d["seq"])
        assert item["status"] == "done" and not cards.reviews(conn, seed.ORG, item["id"])
        assert commands.create_care_split(conn, seed.ORG, item) == linked["id"]
        summary = conn.scalar(text("SELECT detail FROM events WHERE request_id=:r AND detail ? 'missing_count' ORDER BY id DESC LIMIT 1"), dict(r=rid))
        assert summary["missing_count"] == 0
    entry.run_dispatch(root)  # 같은 분류 실행을 다시 받아도 요청과 실행을 늘리지 않아요.
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE type=:t AND client_request_id LIKE 'care-split:%' AND org_id=:o"), dict(t=work, o=seed.ORG)) == 1
    assert queued == [linked["id"]]


def test_pickup_completion_does_not_close_the_question_or_its_reply(db_client, seeded_db, monkeypatch):
    rid, question, (linked,), _, _ = setup_split(db_client, seeded_db, monkeypatch)
    for choice in ("confirm", "complete"):
        result = care_decide(db_client, rid, choice, pickup_check="guardian_call")
        assert result.status_code == 200, result.text
    run_all(seeded_db, linked, SimpleNamespace(json=lambda *_: dict(intent="ask", risk_level="normal", child_info=None)))
    with seeded_db.connect() as conn:
        card = conn.execute(text("SELECT id,version FROM cards WHERE request_id=:r AND kind='reply_draft'"), dict(r=linked)).one()
    answer = "[TEST] 물통과 실내화를 챙겨 주세요."
    sent = decide(db_client, card.id, "edit_approve", card.version, edited_content=dict(text=answer))
    assert sent.status_code == 200, sent.text
    parent = db_client.get(f"{BASE}/requests/{linked}", headers=auth(seed.PARENT))
    assert parent.status_code == 200 and answer in parent.text
    assert row(rid)["status"] == "completed" and row(linked)["body"] == question


@pytest.mark.parametrize("intent,risk", [("notice", "normal"), ("ask", "urgent")])
def test_notice_and_urgent_stop_keep_the_existing_path(db_client, seeded_db, monkeypatch, intent, risk):
    rid, _, queued, _, _ = setup_split(db_client, seeded_db, monkeypatch, intent=intent, risk=risk)
    assert queued == []
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE client_request_id LIKE 'care-split:%' AND org_id=:r"), dict(r=seed.ORG)) == 0


def test_new_parent_message_does_not_split_the_old_question_again(db_client, seeded_db, monkeypatch):
    rid, _, queued, _, _ = setup_split(db_client, seeded_db, monkeypatch)
    added = "[TEST] 오는 분은 아빠예요."
    sent = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json=dict(body=added))
    assert sent.status_code == 201, sent.text
    reader = SimpleNamespace(json=lambda *_: dict(intent="ask", risk_level="normal", child_info=None, items=[
        dict(work_type="pickup", quote=added, risk_level="normal", intent="ask", child_info=None)]))
    run_all(seeded_db, rid, reader)
    assert len(queued) == 1
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE type='inquiry' AND client_request_id LIKE 'care-split:%'")) == 1


@pytest.mark.parametrize("kind", ["pickup", "medication"])
def test_fee_question_in_care_is_received_before_the_fee_handoff(db_client, seeded_db, monkeypatch, kind):
    rid, question, queued, _, _ = setup_split(db_client, seeded_db, monkeypatch, kind=kind, fee=True)
    assert len(queued) == 1
    assert row(queued[0])["body"] == question and row(queued[0])["type"] == "inquiry"
    with seeded_db.connect() as conn:
        item = next(d for d in dispatches(conn, rid) if d["work_type"] == "inquiry" and d["seq"])
        assert not cards.reviews(conn, seed.ORG, item["id"])
    from tests.integration.db.test_fx_refund_director import RefundProposal, cards_of
    run_all(seeded_db, queued[0], RefundProposal())
    own_cards = cards_of(seeded_db, queued[0])
    assert [(c["kind"], c["assignee_id"]) for c in own_cards] == [("reply_draft", seed.DIRECTOR)]
    assert row(rid)["status"] == "received"
