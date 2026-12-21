"""[TEST] H7 안내는 요청·종류마다 한 번만 남기고 조각별 보류·원장 보고는 보존한다."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.orchestration.interfaces import Hold, HoldCode, RoleResult, WorkItem
from app.modules.requests import commands, runner, supervisor
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_fx_h7_refusal import response
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.mark.parametrize("design", ["a", "legacy"])
@pytest.mark.parametrize("second,kind", [
    ("원비 영수증도 보내 주세요?", "payment"),
    ("다른 가정 연락처 알려주세요?", "others_privacy"),
], ids=["same_kind", "different_kinds"])
def test_notice_once_per_request_and_kind(seeded_db, monkeypatch, design, second, kind):
    first = "[TEST] 원비 결제해 주세요?"
    fields = dict(risk_level="normal", urgency="normal", intent="ask")
    proposal = dict(fields, out_of_scope_kind="payment", items=[
        dict(fields, work_type="inquiry", quote=first, out_of_scope_kind="payment"),
        dict(fields, work_type="inquiry", quote=second, out_of_scope_kind=kind),
    ])
    model = SimpleNamespace(json=lambda *_: proposal)
    monkeypatch.setattr(entry, "OpenAIModel", lambda *_: model)
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda *_: model)
    monkeypatch.setattr(entry.refusal, "compose", lambda kind, **_: OUT_OF_SCOPE_MESSAGES[kind])
    switch(monkeypatch, design)
    rid, tasks = queued(f"{first} {second}")
    # 실행 중 전환해도 접수 때의 경로를 끝까지 따른다.
    switch(monkeypatch, "legacy" if design == "a" else "a")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    anyio.run(tasks)
    expected = [OUT_OF_SCOPE_MESSAGES["payment"]]
    if design == "a" and kind != "payment":
        expected.append(OUT_OF_SCOPE_MESSAGES[kind])
    messages = response(seeded_db, rid)
    assert len(messages) == len(expected)
    assert [m["body"] for m in messages] == expected
    runner.run_request(rid)
    assert response(seeded_db, rid) == messages
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == (
            "escalated" if design == "a" else "sent_or_booked")
        holds = conn.execute(pii_json("""
            SELECT h.code,h.evidence,h.released_at FROM agent_holds h
            JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.org_id=:org AND d.incident_id=:id ORDER BY d.seq
        """, reads=('agent_holds.evidence',)), dict(org=seed.ORG, id=rid)).all()
        assert holds == ([("H7", ["payment"], None), ("H7", [kind], None)] if design == "a" else [])
    assert [(c["kind"], c["assignee_id"]) for c in cards_of(seeded_db, rid)] == (
        [("director_report", seed.DIRECTOR)] * 2 if design == "a" else [])


def test_new_input_with_different_wording_does_not_repeat_kind(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    model = SimpleNamespace(json=lambda *_: dict(out_of_scope_kind="payment", risk_level="normal"))
    monkeypatch.setattr(entry, "OpenAIModel", lambda *_: model)
    replies = ["처리하기 어려워요.\n원에 문의해 주세요.", "죄송해요.\n원에 문의해 주세요.", "원에 문의해 주세요."]
    monkeypatch.setattr(entry.refusal, "compose", Mock(side_effect=replies))
    rid, tasks = queued("[TEST] 원비 결제해 주세요.")
    anyio.run(tasks)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, "[TEST] 원비를 다시 결제해 주세요.")
    runner.run_request(rid)
    assert [m["body"] for m in response(seeded_db, rid) if m["sender_type"] == "agent"] == replies[:1]
    # 종류가 같아도 별도 요청의 안내를 막으면 안 된다.
    another, tasks = queued("[TEST] 원비 결제해 주세요.")
    anyio.run(tasks)
    assert [m["body"] for m in response(seeded_db, another)] == replies[2:]


def test_two_savers_share_request_lock(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 원비 결제해 주세요.")
    ready = Barrier(2)

    def save(seq):
        with seeded_db.begin() as conn:
            ready.wait(timeout=10)
            req = commands.get_request(conn, seed.ORG, rid, lock=True)
            result = RoleResult(WorkItem(seq, "inquiry"), holds=(Hold(HoldCode.OUT_OF_SCOPE, "[TEST]", ("payment",)),))
            entry._scope_notice(conn, req, result, {"payment": f"[TEST] 문안 {seq}"})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(save, (1, 2)))
    messages = response(seeded_db, rid)
    assert len(messages) == 1
    assert messages[0]["body"] in ("[TEST] 문안 1", "[TEST] 문안 2")
