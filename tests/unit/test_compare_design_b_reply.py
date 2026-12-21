"""상담 도구의 항목별 카드·보류·근거를 사건 DB에서 확인해요."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import text

from agents.compare.design_b import storage
from agents.compare.design_b.tools import event_check
from agents.compare.design_b.workbenches import consult_reply
from agents.compare.design_b.workbenches.consult_case import open_case
from agents.guardrails.sensitive import mask_nested
from app.modules.documents import embedding
from tests.unit.test_compare_design_b_storage import engine as engine
from tests.unit.test_compare_design_b_tools import CHILD, PARENT, STAFF, box


@pytest.fixture
def opened(engine):
    def create(*jobs, scope=PARENT, version=1):
        tools = box(engine, job=jobs[0], scope=scope, version=version)
        if scope.guardian_id:
            tools.event = replace(tools.event, request_types=jobs)
        open_case(engine, tools.event, jobs, scope=scope)
        return tools
    return create


def test_answer_gap_keeps_card_and_other_items_open(opened, monkeypatch):
    tools = opened("inquiry", "complaint", "consultation")
    card = tools.call("draft_answer", {})
    assert card["status"] == "pending" and card["draft"]["no_evidence"]
    assert tools.call("draft_answer", {}) == card and len(tools.trace.holds) == 1
    assert set(tools.call("case_status", {})["pending"]) == {"complaint", "consultation"}
    tools.job = "complaint"
    for name, args in [("child_records", {}), ("documents", {"doc_type": "menu", "query": "점심"}),
                       ("documents", {"doc_type": "schedule", "query": "행사"})]:
        with pytest.raises(PermissionError):
            tools.call(name, args)
    tools.call("law_article", {"key": "infection"})
    assert not tools.call("draft_answer", {})["draft"]["no_evidence"]
    items = {i["job"]: i for i in tools.call("case_status", {})["items"]}
    assert items["inquiry"]["status"] == "held" and items["complaint"]["status"] == "done"
    assert items["complaint"]["evidence_ids"] == [-1] and len(tools.trace.holds) == 1
    assert items["inquiry"]["card_id"] != items["complaint"]["card_id"]

    monkeypatch.setattr(embedding, "enabled", lambda: False)
    tools = opened("inquiry", "complaint", version=2)
    assert consult_reply.answer_context(tools)["child"]
    assert not tools.call("documents", {"doc_type": "notice", "query": "zzzz xxxx"})
    chunks = tools.call("documents", {"doc_type": "notice", "query": "과학관 zzzz"})
    assert 0 < len(chunks) <= 8 and "과학관" in chunks[0]["content"]
    assert not tools.found["complaint"]
    card = tools.call("draft_answer", {})
    assert card["draft"]["evidence"][0]["chunk_id"] == chunks[0]["chunk_id"]
    assert not tools.trace.holds and tools.case_status()["pending"] == ["complaint"]


def test_prep_links_only_confirmed_bookings_for_today(opened, engine):
    tools = opened("consult_prep", scope=CHILD)
    booking, = tools.call("consult_history", {})
    assert booking["status_label"] == "확정"
    args = {"kind": "director_report", "payload": {"text": "[TEST] 상담 준비", "evidence_ids": [7]}}
    draft = tools.call("write_card", args)["draft"]
    assert booking["start"].strftime("%H:%M") in draft["text"]
    assert draft["evidence_ids"] == mask_nested([7, str(booking["id"])])
    assert tools.case_status()["items"][0]["evidence_ids"] == draft["evidence_ids"]
    tomorrow = replace(CHILD, now=CHILD.now + timedelta(days=1))
    later = opened("consult_prep", scope=tomorrow, version=2)
    assert later.call("consult_history", {})
    assert later.call("write_card", args)["draft"] == args["payload"]
    with engine.begin() as db:
        db.execute(text("UPDATE design_b.consult_bookings SET status='cancelled' WHERE id=:id"), {"id": booking["id"]})
    cancelled = opened("consult_prep", scope=CHILD, version=3)
    assert cancelled.call("consult_history", {})[0]["status_label"] == "취소"
    assert cancelled.call("write_card", args)["draft"] == args["payload"]


def test_full_day_only_requests_another_day(opened):
    tools = opened("consultation", "inquiry")
    assert tools.call("consult_slots", {"date": "2026-12-12"}) == []
    assert [c["kind"] for c in tools.trace.cards] == ["needs_info"] and not tools.trace.holds
    status = tools.call("case_status", {})
    item = next(i for i in status["items"] if i["job"] == "consultation")
    assert status["pending"] == ["inquiry"] and item["status"] == "done"
    assert item["card_id"] and not tools.trace.reports
    available = opened("consultation", version=2)
    assert available.call("consult_slots", {"date": "2026-12-10"})
    assert not available.trace.cards and not available.trace.holds


def test_correction_uses_this_version_and_respects_pending_card(opened, engine):
    tools = opened("correction", scope=STAFF)
    storage.apply_action(engine, "pending_correction", STAFF, [])
    check = event_check(tools.call("calendar", {"query": "재롱잔치"}), "재롱잔치", STAFF.today)
    pending = next(c["id"] for c in tools.call("open_cards", {}) if c["draft"].get("purpose") == "correction")
    with engine.begin() as db:
        db.execute(text("""
            INSERT INTO design_b.event_ops(event_id,version,facts,conflicts,pending_correction)
            VALUES ('e',1,CAST(:facts AS jsonb),CAST(:conflicts AS jsonb),:pending)
        """), dict(facts=json.dumps(check["facts"]), conflicts=json.dumps(check["conflicts"]), pending=pending))
    with pytest.raises(ValueError):
        tools.call("draft_answer", {})
    assert not tools.trace.cards
    tools = opened("correction", scope=STAFF, version=2)
    with pytest.raises(ValueError):
        tools.call("draft_answer", {})
    with engine.begin() as db:
        db.execute(text("""
            INSERT INTO design_b.event_ops(event_id,version,facts,conflicts)
            SELECT event_id,2,facts,conflicts FROM design_b.event_ops WHERE version=1
        """))
    draft = tools.call("draft_answer", {})["draft"]
    assert draft["purpose"] == "correction" and "원장 확인 후" in draft["text"] and "2026-12-18(금)" in draft["text"]
    assert set(draft["evidence_ids"]) == {f["id"] for f in check["facts"]}
    item, = tools.call("case_status", {})["items"]
    assert item["status"] == "done" and item["evidence_ids"] == draft["evidence_ids"]
    with engine.connect() as db:
        assert db.execute(text("SELECT correction_card FROM design_b.event_ops ORDER BY version")).scalars().all() == [
            None, item["card_id"]]
