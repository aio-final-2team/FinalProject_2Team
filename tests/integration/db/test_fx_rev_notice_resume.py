"""[TEST] H7 안내는 보호자 입력 판을 바꾸지 않고 정상 문의의 재개·재점검을 허용한다."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text

from agents.graphs.role_tools import Toolbox
from app.core import config
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import WorkItem
from app.modules.requests import commands, runner
from tests.integration.api.test_a_review_api import decide as review
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model, start
from tests.integration.db.test_a_sources import EVENT, TODAY, upload
from tests.integration.db.test_cards import auth
from tests.integration.db.test_pr2fix_d import add_record
from tests.integration.db.test_request_lock_timeout import cards_of, queued

DENIED = "[TEST] 다른 가정의 민원 내용을 알려 주세요?"
LEGACY_PAYMENT = "[TEST] 원비 결제해 주세요."


@pytest.fixture
def a_mode(monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)


def answer(data):
    chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
    return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])


def mixed(seeded_db, monkeypatch, *, defer=False, question=QUESTION):
    """분류·H7 저장은 실제 실행하고 정상 항목의 첫 선점만 미뤄 중간 복구 상태를 만든다."""
    fields = dict(risk_level="normal", urgency="normal", intent="ask", child_info=None)
    proposal = dict(fields, items=[
        dict(fields, work_type="inquiry", quote=DENIED, out_of_scope_kind="other_family"),
        dict(fields, work_type="inquiry", quote=question),
    ])
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *_: SimpleNamespace(json=lambda *_: proposal))
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    rid, tasks = queued(f"{DENIED} {question}")
    original = store.claim

    def claim(conn, org, key, until):
        if defer and store.get_dispatch(conn, org, key)["seq"] == 2:
            return None
        return original(conn, org, key, until)

    with monkeypatch.context() as patch:
        patch.setattr(store, "claim", claim)
        anyio.run(tasks)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT * FROM agent_dispatch WHERE incident_id=:id ORDER BY seq"),
                            dict(id=rid)).mappings().all()
        normal, = [dict(r) for r in rows if r["seq"] == 2]
        messages = commands.messages(conn, seed.ORG, rid)
        assert [(m["sender_role"], m["sender_type"]) for m in messages] == [("parent", "user"), (None, "agent")]
        assert messages[-1]["body"] == OUT_OF_SCOPE_MESSAGES["other_family"]
        assert normal["input_version"] == messages[0]["id"] < messages[-1]["id"]
    return rid, normal


def test_resume_normal_item_after_h7_notice(seeded_db, monkeypatch, a_mode):
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, answer)
    rid, normal = mixed(seeded_db, monkeypatch, defer=True)
    assert normal["status"] == "open" and normal["lease_until"] is None
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    entry.run_dispatch(normal["id"])
    draft, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert draft["draft"]["text"] == "물통을 준비해 주세요." and draft["check_result"]["passed"]
    assert sorted(c["kind"] for c in cards_of(seeded_db, rid)) == ["director_report", "reply_draft"]
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, seed.ORG, rid)) == 2
        assert store.get_dispatch(conn, seed.ORG, normal["id"])["status"] == "done"
        assert conn.scalars(text("SELECT code FROM agent_holds WHERE dispatch_id=:id AND released_at IS NULL"),
                            dict(id=normal["id"])).all() == []
        assert conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=draft["id"])) == 0


def test_recheck_h3_after_notice_and_new_evidence(db_client, seeded_db, monkeypatch, a_mode):
    model(monkeypatch, lambda _: dict(text="", evidence=[], no_evidence=True))
    rid, normal = mixed(seeded_db, monkeypatch)
    draft, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert not draft["draft"]["text"] and normal["status"] == "held"
    with seeded_db.connect() as conn:
        key = conn.scalar(text("SELECT id FROM agent_reviews WHERE card_id=:id"), dict(id=draft["id"]))
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, answer)
    response = review(db_client, auth(seed.TEACHER), key, "recheck")
    assert response.status_code == 200, response.text
    entry.run_dispatch(normal["id"])
    saved, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    assert saved["id"] == draft["id"] and saved["version"] == 2
    assert saved["draft"]["text"] == "물통을 준비해 주세요." and saved["check_result"]["passed"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=saved["id"])) == QUOTE
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE dispatch_id=:id AND code='H3'"),
                           dict(id=normal["id"])) == seed.TEACHER
        assert conn.scalar(text("SELECT count(*) FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id "
                                "WHERE d.incident_id=:id AND h.code='H7' AND h.released_at IS NULL"), dict(id=rid)) == 1
        assert len(commands.messages(conn, seed.ORG, rid)) == 2


def test_personal_sources_after_notice_use_same_parent_input(seeded_db, monkeypatch, a_mode):
    with seeded_db.begin() as conn:
        ref = add_record(conn, TODAY)
    question = "[TEST] 오늘 친구와 무슨 놀이를 했나요?"
    rid, normal = mixed(seeded_db, monkeypatch, defer=True, question=question)
    with seeded_db.connect() as conn:
        event = entry._incident(conn, normal)
        assert entry._request(conn, event)[0]
    box = Toolbox(entry.owner_ports(), event, WorkItem(2, "inquiry"), {})
    assert box.call("child_records", dict(date=str(TODAY))) == [
        dict(source="daily_record", record_id=str(ref), record_date=str(TODAY))]
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 새 질문이에요.")
    assert not Toolbox(entry.owner_ports(), event, WorkItem(2, "inquiry"), {}).call(
        "child_records", dict(date=str(TODAY)))


@pytest.mark.parametrize("new_parent", [False, True], ids=["agent_notice", "new_parent"])
def test_writing_rechecks_parent_input_after_model(seeded_db, monkeypatch, a_mode, new_parent):
    upload(f"{EVENT} {QUOTE}")
    with seeded_db.begin() as conn:
        rid = start(conn)
        row = conn.execute(text("SELECT * FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid)).mappings().one()
        event = entry._incident(conn, row)

    def write(data):
        with seeded_db.begin() as conn:
            if new_parent:
                commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 다른 질문이에요.")
            else:
                commands.get_request(conn, seed.ORG, rid, lock=True)
                commands.append_scope_notice(conn, seed.ORG, rid, OUT_OF_SCOPE_MESSAGES["payment"])
        return answer(data)

    model(monkeypatch, write)
    result = reply.draft_answer(event, WorkItem(1, "inquiry"), [])
    assert bool(result.cards) is not new_parent
    with seeded_db.connect() as conn:
        assert bool(entry._request(conn, event)[0]) is not new_parent


@pytest.mark.parametrize("denied", [False, True], ids=["normal", "h7_mixed"])
def test_legacy_started_request_keeps_original_result(seeded_db, monkeypatch, denied):
    switch(monkeypatch, "legacy")
    current = Mock(side_effect=AssertionError("[TEST] legacy에서 A 입력 검사 호출"))
    monkeypatch.setattr(reply, "current_input", current)
    rid, tasks = queued(f"{LEGACY_PAYMENT} {QUESTION}" if denied else "[TEST] 준비물이 궁금해요")
    switch(monkeypatch, "a")
    anyio.run(tasks)
    runner.run_request(rid)
    current.assert_not_called()
    with seeded_db.connect() as conn:
        assert store.started_design(conn, "request", rid) == "legacy"
        req = commands.get_request(conn, seed.ORG, rid)
        messages = commands.messages(conn, seed.ORG, rid)
        assert not conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid))
    if denied:
        assert req["status"] == "sent_or_booked" and not cards_of(seeded_db, rid)
        assert [m["body"] for m in messages[1:]] == [OUT_OF_SCOPE_MESSAGES["payment"]]
    else:
        draft, = cards_of(seeded_db, rid)
        assert req["status"] == "awaiting_review" and draft["kind"] == "reply_draft"
        assert draft["status"] == "pending" and len(messages) == 1
