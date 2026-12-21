"""상담 사건철과 행사 점검을 복원한 사건 DB와 오프라인 대본으로 확인해요."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from agents.compare.design_b import queries, storage
from agents.compare.design_b.workbenches.consult_case import add_item, close_item, open_case, remaining
from agents.compare.worker import encode
from app.modules.documents import embedding
from tests.unit.test_compare_design_b_storage import engine as engine
from tests.unit.test_compare_design_b_tools import PARENT, STAFF, box


def _check(tools, topic):
    action = tools.trace.model("GATHER").json("", encode({
        "jobs": [tools.job], "context": {}, "body": f"[TEST] {topic} 점검",
        "tools": tools.specs(), "history": [], "step": 1, "untrusted_data_fields": ["body"],
    }))
    assert action["tool"] == "event_check"
    return tools.call(action["tool"], action["args"])


def test_case_reopens_without_reset_and_isolates_scope_and_version(engine):
    tools = box(engine, scope=PARENT)
    event = SimpleNamespace(id=tools.event.id, version=1, scope=PARENT,
                            classifications={"inquiry": {"intent": "notice"}})
    assert open_case(engine, event, ["inquiry"]) == ("e", 1)
    assert tools.call("case_status", {}) == {"items": [], "pending": []}
    jobs = ["consultation", "inquiry", "complaint", "consultation"]
    open_case(engine, event, jobs)
    close_item(engine, event, "consultation", "failed")
    close_item(engine, event, "complaint", "skipped")
    open_case(engine, event, jobs)
    assert remaining(engine, event) == ["inquiry"]
    with pytest.raises(PermissionError):
        open_case(engine, event, ["correction"], scope=STAFF)
    assert not box(engine).call("case_status", {})["items"]
    second = replace(tools.event, version=2)
    open_case(engine, second, ["consultation"], scope=PARENT)
    assert remaining(engine, second) == ["consultation"]
    tools.call("write_card", {"kind": "reply_draft", "payload": {"text": "[TEST] 답", "evidence_ids": [12]}})
    close_item(engine, event, "inquiry", "held")
    state = tools.call("case_status", {})
    assert not state["pending"]
    assert [i["status"] for i in state["items"]] == ["skipped", "failed", "held"]
    assert state["items"][-1]["card_id"] and state["items"][-1]["evidence_ids"] == [12]


def test_conflict_holds_check_and_adds_one_local_correction(engine):
    tools = box(engine, job="event_check")
    storage.apply_action(engine, "recital_shift", STAFF, [])
    open_case(engine, tools.event, ["event_check", "inquiry"], scope=STAFF)
    result = _check(tools, "재롱잔치")
    assert result["conflicts"] and _check(tools, "재롱잔치") == result
    state = tools.call("case_status", {})
    assert state["pending"] == ["correction", "inquiry"]
    held = next(i for i in state["items"] if i["job"] == "event_check")
    assert held["status"] == "held" and held["evidence_ids"] == [f["id"] for f in result["facts"]]
    assert next(i for i in state["items"] if i["job"] == "correction")["evidence_ids"] == held["evidence_ids"]
    assert all(f["date"] in held["reason"] for f in result["facts"])
    assert len(tools.trace.holds) == 1 and not tools.trace.cards and not tools.trace.reports
    tools.job = "correction"
    tools.call("event_check", {"query": "없는행사"})
    assert len(tools.trace.holds) == 1
    tools.call("write_card", {"kind": "reply_draft", "payload": {
        "purpose": "correction", "text": "[TEST] 원장 확인 후 정정", "evidence_ids": held["evidence_ids"]}})
    assert tools.trace.cards[-1]["draft"]["text"] != "[TEST] 원장 확인 후 정정"
    add_item(engine, tools.event, "correction")
    assert remaining(engine, tools.event) == ["inquiry"]
    with engine.connect() as conn:
        op = conn.execute(text("SELECT * FROM design_b.event_ops")).one()
        assert (op.facts, op.conflicts, op.pending_correction) == (result["facts"], result["conflicts"], None)
        assert op.correction_card == conn.scalar(text("SELECT id FROM design_b.cards WHERE event_id='e'"))
        assert conn.scalar(text("SELECT evidence FROM design_b.holds")) == held["evidence_ids"]
        assert conn.scalar(text("SELECT count(*) FROM design_b.dispatches")) == 0


def test_clean_report_weekday_hold_and_existing_correction(engine):
    clean = box(engine, job="event_check")
    assert not clean.call("event_check", {"query": "없는행사"})["facts"]
    assert not clean.trace.cards and remaining(engine, clean.event) == ["event_check"]
    checked = _check(clean, "재롱잔치")
    card, = clean.trace.cards
    assert card["kind"] == "director_report" and card["status"] == "pending"
    assert card["draft"]["evidence_ids"] == [f["id"] for f in checked["facts"]]
    assert "2026-12-18(금)" in card["draft"]["text"] and not clean.trace.holds
    assert not remaining(engine, clean.event)
    storage.apply_action(engine, "weekday_error", STAFF, [])
    weekday = box(engine, job="event_check", version=2)
    assert any(c["kind"] == "weekday" for c in _check(weekday, "크리스마스")["conflicts"])
    assert weekday.trace.holds and remaining(engine, weekday.event) == ["correction"]
    storage.apply_action(engine, "pending_correction", STAFF, [])
    pending = box(engine, job="event_check", version=3)
    _check(pending, "재롱잔치")
    assert pending.trace.holds and not pending.trace.cards
    assert [i["status"] for i in pending.call("case_status", {})["items"]] == ["held"]
    correction = box(engine, job="correction", version=4)
    _check(correction, "재롱잔치")
    assert not correction.trace.holds and not correction.trace.cards
    assert correction.call("case_status", {})["items"][0]["status"] == "skipped"
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT facts FROM design_b.event_ops WHERE version=1")) == checked["facts"]
        op = conn.execute(text("SELECT * FROM design_b.event_ops WHERE version=3")).one()
        assert str(op.pending_correction) == "bd3521c2-dd34-53b4-8210-3ccc9fe11524" and op.correction_card is None
    unrelated = box(engine, job="event_check", version=5)
    _check(unrelated, "크리스마스")
    assert remaining(engine, unrelated.event) == ["correction"]
    unrelated.job = "correction"
    _check(unrelated, "재롱잔치")
    assert remaining(engine, unrelated.event) == ["correction"]
    assert not any(c["draft"].get("purpose") == "correction" for c in unrelated.call("open_cards", {}))
    assert unrelated.call("draft_answer", {})["draft"]["purpose"] == "correction"


def test_event_evidence_stays_with_its_job_and_preserves_each_meeting(engine, monkeypatch):
    tools = box(engine, job="event_check")
    descriptions = {s["name"]: s["description"] for s in tools.specs()}
    assert "행사 핵심어 한 낱말" in descriptions["event_check"]
    assert "행사 이름 한 가지로" in descriptions["calendar"]
    assert "job은 현재 jobs 중 하나, args={}" in descriptions["case_status"]
    inquiry = box(engine, scope=PARENT, version=2)
    open_case(engine, inquiry.event, ["inquiry"], scope=PARENT)
    inquiry.call("calendar", {})
    assert not inquiry.found["inquiry"]
    result = inquiry.call("event_check", {"query": "과학관"})
    assert not inquiry.trace.cards and not inquiry.trace.holds
    draft = inquiry.call("draft_answer", {})["draft"]
    assert not draft["no_evidence"]
    cited = draft["evidence"][0]["chunk_id"]
    assert cited in {f["id"] for f in result["facts"]}
    assert inquiry.call("case_status", {})["items"][0]["evidence_ids"] == [cited]

    monkeypatch.setattr(embedding, "enabled", lambda: False)
    repeated = box(engine, scope=PARENT, version=5)
    calendar = repeated.call("calendar", {"query": "과학관"})
    repeated.call("event_check", {"query": "과학관"})
    documents = repeated.call("documents", {"doc_type": "notice", "query": "과학관"})
    ids = [c["chunk_id"] for group in repeated.found["inquiry"] for c in group]
    assert {c["id"] for c in calendar} & {c["chunk_id"] for c in documents}
    assert set(ids) == {c["id"] for c in calendar} | {c["chunk_id"] for c in documents}
    assert len(ids) == len(set(ids))
    repeated.job = "complaint"
    assert {c["source"] for c in repeated.call("calendar", {"query": "과학관"})} == {"notice"}
    assert not repeated.found["complaint"]

    lines = ["12/14(월) [TEST] 공방 준비", "12/21(월) [TEST] 공방 발표"]
    rows = [dict(source=source, document_id=n, id=n, document_title="[TEST] 공방", content="\n".join(lines))
            for n, source in enumerate(("notice", "schedule"), 1)]
    monkeypatch.setattr(queries, "chunks", lambda box, types: rows)
    assert not tools.call("event_check", {"query": "공방 준비 발표"})["facts"]
    tools.call("event_check", {"query": "공방"})
    card, = tools.trace.cards
    assert all(line in card["draft"]["text"] for line in lines)
    assert card["draft"]["evidence_ids"] == [1, 2] and not tools.found
    mixed = box(engine, job="consult_prep", version=4)
    open_case(engine, mixed.event, ["consult_prep", "event_check"], scope=STAFF)
    mixed.call("write_card", {"kind": "director_report", "payload": {"purpose": "consult_prep", "text": "[TEST] 준비"}})
    mixed.job = "event_check"
    rows[1]["content"] = rows[1]["content"].replace("공방", "작업실")
    assert mixed.call("event_check", {"query": "공방"})["facts"]
    assert mixed.case_status()["pending"] == ["event_check"] and len(mixed.trace.cards) == 1
    assert mixed.trace.cards[0]["draft"]["text"] == "[TEST] 준비"
    storage.apply_action(engine, "pending_correction", STAFF, [])
    rows[0]["content"] = "12/21(월) [TEST] 재롱잔치"
    rows[1]["content"] = "12/22(화) [TEST] 재롱잔치"
    later = box(engine, job="event_check", version=3)
    assert _check(later, "재롱잔치")["conflicts"]
    assert remaining(engine, later.event) == ["correction"]
