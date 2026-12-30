"""[TEST] PR #545의 두 장애 도구를 현재 A 작업자와 실제 DB에 재생해요."""
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from agents.graphs.dispatch import _save
from agents.graphs.role_worker import run_worker
from app.core import users
from app.mock import seed
from app.modules.orchestration import entry, review_actions, store
from app.modules.orchestration.interfaces import WorkItem
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_reply import start
from tests.integration.db.test_a_intake import dispatches

CASES = [c for c in json.loads((Path(__file__).resolve().parents[3] /
         "data/evaluation/agent_compare/2026-12-16-150/cases.json").read_text()) if c.get("fail_tool")]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
@pytest.mark.parametrize("failure", ["exception", "timeout", "none", "empty"])
def test_tool_failure_leaves_hold(seeded_db, monkeypatch, case, failure):
    name = case["fail_tool"]
    job = "consultation" if name == "consult_slots" else "inquiry"
    body = case["event"][0]["body"]
    with seeded_db.begin() as conn:
        source = start(conn, job, body)
        root = next(r for r in dispatches(conn, source) if r["seq"] is None)
        event = entry._incident(conn, root)
        event = replace(event, scope=replace(event.scope, today=date(2026, 12, 9)))
        until = deadline(conn)
        claim = store.claim(conn, seed.ORG, root["id"], until)
        item = WorkItem(1, job)
        key, = store.register_items(conn, seed.ORG, claim, (item,))
        assigned = store.claim(conn, seed.ORG, key, until)
    ports = entry.owner_ports()
    call = Mock(side_effect=RuntimeError("[TEST] 장애") if failure == "exception" else
                TimeoutError("[TEST] 제한") if failure == "timeout" else None,
                return_value=None if failure == "none" else [])
    monkeypatch.setattr(ports.schedule if job == "consultation" else ports.reply, name, call)
    model = SimpleNamespace(json=lambda *_: dict(tool=name, args={"date": "2026-12-09"} if job == "consultation" else {}))
    result, = run_worker(ports, event, [(item, body, {})],
                        dict(slot_preferences={item: {}}), model=model)
    _save(ports, event, assigned, result, {})
    # 빈 상담 목록은 정상적인 후보 없음이고, 빈 작성 결과는 도구 계약 위반이에요.
    expected = [] if job == "consultation" and failure == "empty" else ["H2"]
    with seeded_db.connect() as conn:
        assert conn.scalars(text("SELECT code FROM agent_holds WHERE dispatch_id=:id"), dict(id=key)).all() == expected
        assert store.get_dispatch(conn, seed.ORG, key)["status"] == ("held" if expected else "done")
        if not expected:
            assert result.needs_info == ("맞는 빈 시간을 찾지 못했어요. 다른 가능한 날짜를 알려 주세요.",)
            assert conn.scalar(text("SELECT card_id FROM agent_reviews WHERE dispatch_id=:id"), dict(id=key))
            return
    # 예외·시간 초과·빈 응답 모두 같은 보류 검토로 가요.
    rows = review_actions.listing(users.get_user(seed.DIRECTOR), None, None, 1, 20)["items"]
    assert rows and rows[0]["target"]["source_id"] == str(source)
    assert ("H2" in rows[0]["reason"]) == bool(expected)
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT assignee_id FROM agent_reviews WHERE dispatch_id=:id"), dict(id=key)) == seed.DIRECTOR


@pytest.mark.parametrize("name,kind", [("consult_slots", "consultation"), ("draft_answer", "inquiry")])
@pytest.mark.parametrize("failure", ["exception", "timeout", "none"])
def test_entry_tool_failure_leaves_one_teacher_card(seeded_db, monkeypatch, name, kind, failure):
    from tests.integration.db.test_a_reply import run

    call = Mock(side_effect=RuntimeError("[TEST]") if failure == "exception" else
                TimeoutError("[TEST]") if failure == "timeout" else None, return_value=None)
    owner_ports = entry.owner_ports

    def ports(*args):
        result = owner_ports(*args)
        monkeypatch.setattr(result.schedule if kind == "consultation" else result.reply, name, call)
        return result

    monkeypatch.setattr(entry, "owner_ports", ports)
    with seeded_db.begin() as conn:
        source = start(conn, kind, "[TEST] 상담 시간을 알려 주세요." if kind == "consultation" else "[TEST] 안내 부탁해요?")
    result, = run(seeded_db, source)
    assert [h.code for h in result.holds] == ["H2"]
    assert not review_actions.listing(users.get_user(seed.DIRECTOR), None, None, 1, 20)["items"]
    with seeded_db.connect() as conn:
        card, = conn.execute(text("SELECT kind,assignee_id FROM cards WHERE request_id=:id"), dict(id=source)).all()
        assert card == ("reply_draft", seed.TEACHER)
        assert conn.scalars(text("SELECT detail->>'handoff_reason' FROM events WHERE request_id=:id AND detail ? 'handoff_reason'"),
                            dict(id=source)).all() == ["ai_failed"]
    assert call.call_count == (2 if failure == "timeout" else 1)
