"""[TEST] 배정 판별 결과·호출 순서·최초 위험과 실제 이관을 검증한다."""

from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query

from agents.graphs.dispatch import dispatch
from app.core import config, users
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import CardDraft, RoleResult
from app.modules.requests import agent_stub, commands
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_cards import BASE, auth

from tests.integration.db.test_a_reviews import database as database

ORG = seed.ORG
PRIVATE = "[TEST] 비공개 요청"


@pytest.fixture(scope="module")
def seeded_db(database):
    """한 원을 쓰고 요청 ID나 이력 시작점으로 이번 호출만 대조한다."""
    return database


def history(engine, rid, action):
    with engine.connect() as conn:
        rows = list(conn.scalars(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id
                                          AND action=:act ORDER BY id"""), dict(id=rid, act=action)))
    assert PRIVATE not in str(rows)
    return rows


def execute(engine, *, model=None, broken=False, empty=False, body=PRIVATE):
    with engine.begin() as conn:
        rid = start(conn, body=body)
        root = conn.execute(text("SELECT * FROM agent_dispatch WHERE incident_id=:rid"),
                            dict(rid=rid)).mappings().one()
        event = entry._incident(conn, root)
        until = deadline(conn)
        claim = store.claim(conn, ORG, root["id"], until)
    ports = entry.owner_ports()
    if broken:
        ports.reply.draft_answer = Mock(side_effect=TimeoutError(PRIVATE))
    else:
        def draft(event, item, sources):
            return RoleResult(item, () if empty else (CardDraft("reply_draft", "inquiry", {"text": PRIVATE}),))
        ports.reply.draft_answer = draft
    dispatch(event, ports, claim, lease_until=until, body=body, workers={"reply": model}, parallel=False)
    return rid


@pytest.mark.parametrize("debug", [True, False])
def test_exception_including_last_step(seeded_db, monkeypatch, debug):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail="debug" if debug else "basic"))
    rid = execute(seeded_db, broken=True)
    row, = [r for r in history(seeded_db, rid, "checked") if "dispatch_status" in r]
    assert row["role"] == "reply" and row["steps_used"] == 1 and not row["limit_hit"]
    assert row["tool_mode"] == "fixed" and row["failed_step"] == 1
    assert row["error_type"] == "TimeoutError"
    assert ("tool_sequence" in row) == debug
    if debug:
        assert row["tool_sequence"] == [{"tool": "draft_answer", "result": "TimeoutError"}]
    held, = history(seeded_db, rid, "held")
    assert held["code"] == "H2" and held["error_type"] == "TimeoutError"


def test_selection_does_not_log_bad_tool_or_arguments(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail="debug"))
    model = Mock()
    model.json.side_effect = [dict(tool=PRIVATE, args={"query": PRIVATE}), dict(tool="draft_answer")]
    rid = execute(seeded_db, model=model)
    row, = [r for r in history(seeded_db, rid, "checked") if "dispatch_status" in r]
    assert (row["steps_used"], row["tool_mode"], row["failed_step"]) == (2, "model", 1)
    assert [s["tool"] for s in row["tool_sequence"]] == ["invalid", "draft_answer"]
    assert row["tool_sequence"][-1]["result"] == "ok"


def test_shared_limit_and_handoff(seeded_db):
    model = Mock()
    model.json.return_value = dict(tool=PRIVATE)
    rid = execute(seeded_db, model=model, body=PRIVATE + "? 두 번째?")
    rows = history(seeded_db, rid, "checked")
    items = [r for r in rows if "dispatch_status" in r]
    assert [r["steps_used"] for r in items] == [16, 0]
    assert all(r["limit_hit"] for r in items)
    summary, = [r for r in rows if "expected_count" in r]
    assert summary["expected_count"] == 2 and summary["handoff_count"] == 1
    assert summary["role_calls"] == {"reply": 16}


@pytest.mark.parametrize("missing", [False, True])
def test_actual_saved_output_and_no_check(seeded_db, monkeypatch, missing):
    if missing:
        from app.modules.cards import commands as cards
        monkeypatch.setattr(cards, "save_review", lambda *a, **kw: None)
        monkeypatch.setattr(cards, "save_card", lambda *a, **kw: None)
    rid = execute(seeded_db, body=PRIVATE + "? 문의?")
    summary, = [r for r in history(seeded_db, rid, "checked") if "expected_count" in r]
    assert summary["design"] == summary["started_design"] == "a"
    assert summary["expected_count"] == 2 and summary["missing_count"] == (2 if missing else 0)
    assert summary["completed_count"] == int(not missing) and summary["handoff_count"] == 0
    assert summary["incident_id"] == str(rid) and summary["input_version"] > 0
    assert summary["check_ran"] is False
    assert summary["rework_count"] is None and summary["unresolved_count"] is None


def test_h6_no_hold_code_raise_and_reclassify(db_client, seeded_db):
    with seeded_db.begin() as conn:
        rid = start(conn, body=PRIVATE + " 다쳤어요")
    model = Mock()
    model.json.return_value = dict(risk_level="normal", risk_reason=PRIVATE)
    run(seeded_db, rid, model)
    with seeded_db.connect() as conn:
        cid = conn.scalar(text("SELECT id FROM cards WHERE request_id=:id"), dict(id=rid))
    assert not history(seeded_db, rid, "held")
    row, = [r for r in history(seeded_db, rid, "checked") if "dispatch_status" in r]
    assert row["code"] == "H6" and row["urgency"] == "urgent" and row["steps_used"] == 0
    classified, = history(seeded_db, rid, "classified")
    assert classified["initial_risk_level"] == "urgent" and classified["code_raised"] is True
    assert classified["proposed_risk_level"] == "normal"
    response = db_client.post(f"{BASE}/cards/{cid}/reclassify", headers=auth(seed.DIRECTOR),
                              json=dict(version=1, risk_level="normal", reason="[TEST] 확인"))
    assert response.status_code == 200
    changed, = history(seeded_db, rid, "risk_reclassified")
    assert (changed["initial_risk_level"], changed["final_risk_level"], changed["code_raised"]) == (
        "urgent", "normal", True)


@pytest.mark.parametrize("notice", ["payment", "other_family", "others_privacy", "other_teacher"])
def test_legacy_notice_and_actual_assignment(seeded_db, notice):
    consultation = notice == "other_teacher"
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), design="legacy",
                                  type="consultation" if consultation else "inquiry", trace_id="[TEST]",
                                  client_request_id=str(uuid4()), child_id=seed.CHILD, body=PRIVATE)
    rid = req["id"]
    fields = dict(topic_key="other", urgency="normal", risk_level="normal", risk_category=None,
                  intent="ask", out_of_scope_kind=notice)
    agent_stub.run_request(rid, prepared_fields=fields)
    assigned, = history(seeded_db, rid, "assigned")
    assert assigned["notice_kind"] == notice and assigned["handed_off"] is consultation
    assert assigned.get("route_code") != "admin"
    end = history(seeded_db, rid, "info_requested" if consultation else "out_of_scope_answered")[-1]
    assert end["started_design"] == end["design"] == "legacy"
    assert end["expected_count"] is None and end["missing_count"] is None
    assert (end["completed_count"], end["handoff_count"]) == (int(not consultation), int(consultation))


def test_final_outcome_once_after_retry(seeded_db):
    from app.modules.orchestration.flow_audit import outcomes
    from app.modules.requests.events import record

    def counts(c):
        return next(((r.completed_count, r.handoff_count) for r in outcomes(c, ORG) if r.design == "a"), (0, 0))

    with seeded_db.begin() as conn:
        before = counts(conn)
        rid = start(conn)
        req = commands.get_request(conn, ORG, rid)
        for handoff in (0, 1, 1):
            record(conn, req, "checked", started_design="a", completed_count=1-handoff, handoff_count=handoff)
        assert counts(conn) == (before[0], before[1]+1)
    assert PRIVATE not in str(history(seeded_db, rid, "checked"))
