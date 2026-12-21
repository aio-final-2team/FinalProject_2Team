"""[TEST] PR4의 복합 접수에서도 항목별 분류 출처와 원문 없는 기록을 유지한다."""

import json
from dataclasses import replace

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query

from app.core import config
from tests.integration.db.test_fx_m6mt_requests import X14, items, scenario as scenario


@pytest.mark.parametrize("detail", ["basic", "debug"])
def test_mixed_classification_preserves_audit(seeded_db, scenario, monkeypatch, detail):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=detail))
    create, calls, _, _ = scenario
    proposal = [dict(part, topic_key="fee", urgency="normal", risk_level="normal", intent="ask")
                for part in items(X14)]
    rid = create(X14, proposal=proposal)
    with seeded_db.connect() as conn:
        rows = conn.execute(event_query("""SELECT d.work_type,d.evidence_start,d.evidence_end,jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail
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
        details = conn.scalars(event_query("""SELECT jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail
            FROM events e JOIN agent_dispatch d ON e.detail->>'dispatch_id'=d.id::text
            WHERE d.incident_id=:id AND d.work_type='complaint' AND e.action='assigned'"""), dict(id=rid))
        repeated = next((json.dumps(detail['flags']['repeat']) for detail in details if 'flags' in detail), None)
    assert repeated == "true"
