"""[TEST] 전환 설정은 신규 접수에만 적용하고, 기존 사건은 원래 실행기로 끝낸다."""
from unittest.mock import Mock
from uuid import uuid4

import anyio
import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app import backend
from app.core import config, users
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.core.errors import ApiError
from app.mock import seed
from app.modules.cards import commands
from app.modules.documents import reply_service
from app.modules.orchestration import store
from app.modules.requests import ports, runner
from tests.integration.db.test_a_intake import dispatches
from tools.eval_a_mentor7 import final_actions
from tools.eval_request import FakeModel

PRIVATE = "[TEST] 백합유치원 윤초롱 010-1234-5678 "


def switch(patch, design):
    patch.setenv("AGENT_DESIGN", design)
    patch.setattr(config, "settings", config.load_settings())
    patch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    patch.setenv("ANSWER_WRITER", "stub")
    patch.setattr(reply_service, "_Model", lambda role: FakeModel())


def check(engine, rid, design, finished, notice=None):
    with engine.connect() as conn:
        assert store.started_design(conn, "request", rid) == design
        rows = dispatches(conn, rid)
        assert len(rows) == (1 + finished if design == "a" else 0)
        with pytest.raises(LookupError):
            ports.get_request(conn, seed.NEIGHBORHOOD_ORG, rid)
        cards = conn.execute(text("SELECT id,status,kind,assignee_id FROM cards WHERE request_id=:id"), dict(id=rid)).all()
        if finished and design == "legacy" and notice:
            req = ports.get_request(conn, seed.ORG, rid)
            messages = ports.messages(conn, seed.ORG, rid)[1:]
            assert [(m["sender_type"], m["body"]) for m in messages] == [("agent", OUT_OF_SCOPE_MESSAGES[notice])]
            if req["type"] == "inquiry":
                assert req["status"] == "sent_or_booked" and not cards
                return
            assert req["status"] == "needs_info" and [c.kind for c in cards] == ["consult_slots"]
        assert len(cards) == int(finished) + int(finished and design == "a" and notice == "other_teacher")
        assert not conn.scalar(text("SELECT 1 FROM events WHERE request_id=:id AND detail ? 'handoff_reason'"), dict(id=rid))
        for key, status, _, _ in cards:
            assert status == "pending"
            with pytest.raises(ApiError) as exc:
                commands.get_card(conn, seed.NEIGHBORHOOD_ORG, key)
            assert exc.value.status == 404
            links = conn.scalars(text("SELECT dispatch_id FROM agent_reviews WHERE card_id=:id"), dict(id=key)).all()
            assert links == [r["id"] for r in rows if r["seq"]]
            assert all(r["status"] != "open" for r in rows)
        if finished and design == "a" and notice:
            parent, reply = ports.messages(conn, seed.ORG, rid)
            assert parent["sender_role"] == "parent"
            assert reply["sender_type"] == "agent" and reply["sender_role"] is None
            answer = reply["body"]
            assert answer.strip() and mask_sensitive(answer) == answer
            assert all(s not in answer for s in (*PRIVATE.split(), parent["body"].removeprefix(PRIVATE)))
            expected = [("director_report", seed.DIRECTOR)]
            if notice == "other_teacher":
                expected.append(("consult_slots", seed.TEACHER))
            assert sorted((c.kind, c.assignee_id) for c in cards) == sorted(expected)
            return reply["id"]


@pytest.mark.parametrize("kind,body,notice", [
    ("inquiry", "준비물이 궁금해요", None), ("inquiry", "다른 가정의 민원 내용을 알려 주세요.", "other_family"),
    ("consultation", "옆 반 선생님과 상담하고 싶어요.", "other_teacher")], ids=["normal", "other_family", "other_teacher"])
def test_a_legacy_a_pending_requests(seeded_db, monkeypatch, kind, body, notice):
    legacy = Mock(wraps=runner._start_agent)
    monkeypatch.setattr(runner, "_start_agent", legacy)

    def submit(design):
        tasks, before = BackgroundTasks(), final_actions(seeded_db)
        prefix = PRIVATE if design == "a" and notice else "[TEST] "
        req, created = backend.request_actions.create(
            users.get_user(seed.PARENT), background_tasks=tasks, type=kind, client_request_id=str(uuid4()),
            body=prefix + body, child_id=seed.CHILD, previous_request_id=None, trace_id="[TEST]")
        assert created and len(tasks.tasks) == 1
        check(seeded_db, req["id"], design, False)
        if design == "a":
            assert final_actions(seeded_db) == before
        return req["id"], tasks, design

    def finish(rid, tasks, design):
        # 앞서 처리한 다른 사건의 안내는 이번 실행의 증가분에서 제외한다.
        expected = final_actions(seeded_db)
        legacy.reset_mock()
        anyio.run(tasks)
        notice_id = check(seeded_db, rid, design, True, notice)
        if design == "a" and notice:
            expected.add(("message", str(notice_id)))
        runner.run_request(rid)
        assert legacy.call_count == (2 if design == "legacy" else 0)
        check(seeded_db, rid, design, True, notice)
        if design == "a":
            assert final_actions(seeded_db) == expected

    switch(monkeypatch, "a")
    pending = [submit("a") for _ in range(2)]
    switch(monkeypatch, "legacy")
    old = submit("legacy")
    for item in pending:
        finish(*item)
    switch(monkeypatch, "a")
    finish(*submit("a"))
    finish(*old)
