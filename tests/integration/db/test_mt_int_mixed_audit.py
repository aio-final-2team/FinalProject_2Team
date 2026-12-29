"""[TEST] PR4의 복합 접수에서도 항목별 분류 출처와 원문 없는 기록을 유지한다."""

from dataclasses import replace

import pytest
from sqlalchemy import text

from app.core import config
from tests.integration.db.test_fx_m6mt_requests import X14, items, scenario as scenario

AI = dict(topic_key="fee", urgency="normal", risk_level="normal", intent="ask")


@pytest.mark.parametrize("detail", ["basic", "debug"])
def test_mixed_classification_preserves_audit(seeded_db, scenario, monkeypatch, detail):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=detail))
    create, calls, _, _ = scenario
    proposal = [dict(part, topic_key="fee", urgency="normal", risk_level="normal", intent="ask")
                for part in items(X14)]
    rid = create(X14, proposal=proposal)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("""SELECT d.work_type,d.evidence_start,d.evidence_end,e.detail
            FROM agent_dispatch d JOIN events e ON e.detail->>'dispatch_id'=d.id::text
            WHERE d.incident_id=:id AND d.seq IS NOT NULL AND e.action='assigned' ORDER BY d.seq"""), dict(id=rid)).all()
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='classified'"),
                           dict(id=rid)) == 1
    assert len(calls) == 1
    assert [row.work_type for row in rows] == [job for job, _ in X14]
    body = " ".join(quote for _, quote in X14)
    for row, (_, quote) in zip(rows, X14, strict=True):
        assert body[row.evidence_start:row.evidence_end] == quote
        assert row.detail["classification_sources"]["topic_key"] == "ai"
        assert row.detail["classification_sources"]["urgency"] == "ai"
        assert row.detail["flags"]["risk_level"] == "normal"
        assert quote not in str(row.detail) and "quote" not in row.detail


def test_mixed_repeat_flag_reaches_resumed_item(seeded_db, scenario, monkeypatch):
    from agents.llm import OpenAIModel

    original = OpenAIModel.json

    def classified(self, system, user):
        result = original(self, system, user)
        return dict(result, topic_key="fee", urgency="normal", risk_level="normal") if self.role == "SUPERVISOR" else result

    monkeypatch.setattr(OpenAIModel, "json", classified)
    create, _, _, _ = scenario
    proposal = [dict(part, topic_key="fee", urgency="normal", risk_level="normal", intent="ask")
                for part in items(X14)]
    rid = None
    for _ in range(3):
        rid = create(X14, proposal=proposal)
    with seeded_db.connect() as conn:
        repeated = conn.scalar(text("""SELECT e.detail->'flags'->>'repeat'
            FROM events e JOIN agent_dispatch d ON e.detail->>'dispatch_id'=d.id::text
            WHERE d.incident_id=:id AND d.work_type='complaint' AND e.action='assigned' AND e.detail ? 'flags'"""), dict(id=rid))
    assert repeated == "true"


def recorded(engine, rid):
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT DISTINCT ON (d.seq) d.work_type,a.detail AS assigned,c.detail AS done FROM agent_dispatch d
            JOIN events a ON a.action='assigned' AND a.detail->>'dispatch_id'=d.id::text
            JOIN events c ON c.action='checked' AND c.detail->>'dispatch_id'=d.id::text AND c.detail ? 'dispatch_status'
            WHERE d.incident_id=:id AND d.seq IS NOT NULL ORDER BY d.seq,c.id DESC"""), dict(id=rid)).all()
        summary = conn.scalar(text("""SELECT detail FROM events WHERE request_id=:id AND detail ? 'started_design'
            ORDER BY id DESC LIMIT 1"""), dict(id=rid))
    return rows, summary


@pytest.mark.parametrize("chosen", ["complaint", "inquiry"])
def test_by_hand_items_keep_their_own_source_without_ai_steps(seeded_db, scenario, chosen):
    """긴급 보고가 앞에 끼거나 고른 종류가 뒤에 붙어도 항목마다 제 분류 출처를 남긴다."""
    create, calls, questions, _ = scenario
    ride = ("pickup", "오늘은 삼촌이 4시에 데리러 가요.")
    first = ("complaint", "[TEST] 어제 친구가 밀어서 무릎을 다쳤는데 연락이 없었어요.") if chosen == "complaint" else (
        "medication", "[TEST] 점심 뒤에 콧물약 3ml 부탁드려요.")
    proposal = [dict(items([first])[0]), dict(items([ride])[0], **AI)]
    rid = create([(chosen, first[1]), ride], proposal=proposal)
    rows, summary = recorded(seeded_db, rid)
    assert [r.work_type for r in rows] == (["complaint", "pickup"] if chosen == "complaint" else ["medication", "pickup"])
    sources = {r.work_type: r.assigned["classification_sources"] for r in rows}
    assert sources["pickup"]["topic_key"] == "ai"
    assert all(s["topic_key"] == "fallback" for job, s in sources.items() if job != "pickup" and "topic_key" in s)
    by_hand = [r for r in rows if r.assigned["flags"].get("by_hand")]
    assert [r.work_type for r in by_hand] == (["pickup"] if chosen == "complaint" else [])
    assert all((r.done["steps_used"], r.done["tool_mode"]) == (0, "skipped") for r in by_hand)
    assert len(calls) == 1 and not questions
    assert summary["expected_count"] == len(rows) and summary["missing_count"] == 0 and summary["handoff_count"] == int(chosen == "complaint")


def test_notice_without_card_is_not_counted_missing(seeded_db, scenario):
    create, _, questions, _ = scenario
    body = "[TEST] 내일부터 새 물통을 보내요."
    rid = create([("inquiry", body)], proposal=[dict(work_type="inquiry", quote=body, intent="notice")], intent="notice")
    (row,), summary = recorded(seeded_db, rid)
    assert (row.done["steps_used"], row.done["tool_mode"], row.done["manual"]) == (0, "skipped", False)
    assert (summary["missing_count"], summary["handoff_count"], summary["completed_count"]) == (0, 0, 1)
    assert not questions and body not in str((row.assigned, row.done, summary))


@pytest.mark.parametrize("risk", ["normal", "urgent"])
def test_ride_beside_an_urgent_report_still_reaches_care(seeded_db, scenario, risk):
    """귀가 부탁까지 긴급으로 분류돼도 원장 보고와 따로 오늘 케어에 올라간다."""
    create, _, _, _ = scenario
    hurt, ride = ("inquiry", "[TEST] 어제 다쳤던 데는 다 나았어요."), ("pickup", "오늘 할머니가 4시에 데리러 가요.")
    report = dict(items([hurt])[0], urgency="urgent", risk_level="urgent", risk_category="child_safety")
    rid = create([hurt, ride], proposal=[report, dict(items([ride])[0], urgency=risk, risk_level=risk)],
                 urgency="urgent", risk_level="urgent", risk_category="child_safety")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "escalated"
        care = conn.execute(text("""SELECT r.type,r.status,m.body FROM events e
            JOIN requests r ON r.id::text=e.detail->>'care_split_request_id'
            JOIN request_messages m ON m.request_id=r.id WHERE e.request_id=:id"""), dict(id=rid)).all()
    assert [(row.type, row.status, row.body) for row in care] == [("pickup", "received", ride[1])]
