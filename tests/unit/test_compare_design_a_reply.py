"""답변 서비스의 보류, 단순 전달, 정정 근거를 사건 DB에서 확인해요."""

import json
from dataclasses import replace

import pytest
from sqlalchemy import text

from agents.compare.design_a.services import reply as service
from tests.unit import test_compare_design_a_tools as tools
from tools.eval_compare.run import Offline

restored, box = tools.restored, tools.box
ASK = replace(tools.EVENT, body="안내와 준비물", request_types=("inquiry",))


class Writer(Offline):
    partial = False

    def json(self, system, user):
        data = json.loads(user)
        if self.role != "DOCUMENT":
            return super().json(system, user)
        chunk = data["chunks"][0]
        evidence = [{"chunk_id": chunk["chunk_id"], "quote": chunk["content"]}]
        fact = dict(text="안내 내용이에요.", evidence=evidence)
        if self.partial:
            return dict(fact, facts=[fact], partial=True, no_evidence=True, unanswered=["준비물"])
        return dict(fact, conflict=True)


class PartialWriter(Writer):
    partial = True


def test_answer_collects_scoped_sources_before_writing(box):
    inquiry = box("inquiry", tools.PARENT, ASK)
    docs = inquiry.call("documents", dict(doc_type="notice", query="과학관 없는검색어"))
    assert docs and all("과학관" in d["content"] or "과학관" in d["document_title"] for d in docs)
    draft = inquiry.call("draft_answer", {})["draft"]
    assert draft["evidence"][0]["chunk_id"] in {d["chunk_id"] for d in docs}
    assert not inquiry.trace.holds

    complaint = box("complaint", tools.PARENT, replace(ASK, id="other", request_types=("complaint",)))
    rows = complaint.call("calendar", {"query": "과학관"})
    assert rows and all(r["source"] == "notice" for r in rows)
    service.collect_calendar(complaint, [dict(rows[0], source="schedule", id=-99)])
    draft = complaint.call("draft_answer", {})["draft"]
    assert draft["evidence"][0]["chunk_id"] in {r["id"] for r in rows}
    assert not complaint.trace.holds
    assert "child" not in service.answer_context(complaint, [])

    personal = box("inquiry", tools.PARENT, replace(ASK, id="personal"))
    records = personal.call("child_records", {})
    assert service.answer_context(personal, records)["child"] == "하늘"
    assert "child" not in service.answer_context(personal, docs)
    draft = personal.call("draft_answer", {})["draft"]
    assert draft["evidence"][0]["record_id"] == records[0]["record_id"]


def test_gap_keeps_card_and_holds_only_missing_or_conflicting_answers(box, restored):
    missing = box("inquiry", tools.PARENT, ASK)
    card = missing.call("draft_answer", {})
    assert card["status"] == "pending" and card["draft"]["no_evidence"]
    assert missing.call("draft_answer", {})["already_exists"]
    assert len(missing.trace.cards) == len(missing.trace.holds) == 1
    for version, factory in [(2, Writer), (3, PartialWriter)]:
        reply = box("inquiry", tools.PARENT, replace(ASK, version=version), factory=factory)
        reply.call("law_article", {"key": "infection"})
        draft = reply.call("draft_answer", {})["draft"]
        assert draft["conflict" if version == 2 else "partial"] and draft["evidence"]
        assert len(reply.trace.holds) == (version == 2) and not reply.trace.reports
    with restored.connect() as conn:
        assert conn.execute(text("""
            SELECT evidence_count,no_evidence,conflict,t.status,d.status FROM design_a.reply_tasks t
            JOIN design_a.dispatch d USING (event_id,version,job) ORDER BY version
        """)).all() == [(0, True, False, "held", "held"), (1, False, True, "held", "held"),
                         (1, True, False, "done", "done")]
        assert conn.scalar(text("SELECT count(*) FROM design_a.holds")) == 2


def test_notice_is_silent_and_complaint_access_stays_restricted(box):
    notice = box("inquiry", tools.PARENT, ASK)
    notice.classification = {"inquiry": {"intent": "notice"}}
    assert notice.call("draft_answer", {}) == {"skipped": "notice"}
    assert not (notice.trace.calls or notice.trace.holds or notice.trace.cards or notice.dispatch.remaining("reply"))
    mixed = replace(ASK, id="mixed", request_types=("inquiry", "complaint"))
    inquiry = box("inquiry", tools.PARENT, mixed)
    inquiry.classification = notice.classification
    assert inquiry.call("draft_answer", {})["kind"] == "reply_draft"
    complaint = box("complaint", tools.PARENT, mixed)
    for name in ("child_records", "daily_notes", "care", "schedule_read"):
        with pytest.raises(PermissionError):
            complaint.call(name, {})
    for kind in ("menu", "schedule"):
        with pytest.raises(PermissionError):
            complaint.call("documents", {"doc_type": kind, "query": "자료"})
    assert not complaint.found and "child_notes" not in complaint.call("memories", {})
    assert complaint.call("draft_answer", {})["already_exists"]
    assert len(complaint.trace.holds) == 1 and not complaint.dispatch.remaining("reply")


def test_correction_uses_only_matching_check_and_respects_pending_card(box, restored):
    reply = box("correction")
    assert reply.call("draft_answer", {})["skipped"] and not reply.trace.cards
    facts = [dict(id=11, source="schedule", date="2026-12-10", weekday="목", line="과학관 견학"),
             dict(id="note", source="daily_note", date="2026-12-11", line="개인 기록"),
             dict(id=13, source="schedule", date="2026-12-14", weekday="월", line="[TEST] 다른 일정"),
             dict(id=-10, source="forecast", date="2026-12-10", line="[TEST] 행사일 예보"),
             dict(id=-11, source="forecast", date="2026-12-11", line="[TEST] 다른 날 예보")]
    with restored.begin() as conn:
        conn.execute(text("""
            INSERT INTO design_a.event_checks(event_id,version,org_id,classroom_id,facts,conflicts,held)
            VALUES ('ev',1,:org,:class,CAST(:facts AS jsonb),'[{"kind":"date","ids":[11,"note"]}]',true),
                   ('ev',1,:org,:class,'[{"id": 12}]','[]',false),
                   ('ev',2,:org,:class,'[{"id": 13}]','[{"kind":"weekday"}]',true)
        """), reply.params | dict(facts=json.dumps(facts)))
    card = reply.call("draft_answer", {})
    draft = card["draft"]
    assert card["kind"] == "reply_draft" and card["status"] == "pending"
    assert draft["purpose"] == "correction" and draft["evidence_ids"] == [11, "note", 13, -10]
    assert all(part in draft["text"] for part in ("원장님 확인", "과학관", "2026-12-10(목)"))
    assert "행사일 예보" in draft["text"] and "다른 날 예보" not in draft["text"]
    assert "개인 기록" not in draft["text"] and not reply.trace.holds
    second = box("correction", event=replace(tools.EVENT, version=2))
    assert second.call("draft_answer", {})["already_exists"] and not second.trace.cards
