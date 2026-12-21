"""[TEST] 기간 끝날짜와 날짜 오류 회차도 H1·정정 멱등성을 유지한다."""
from dataclasses import replace

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.core import config
from app.modules.documents import ingest
from app.modules.orchestration import entry
from tests.integration.db.test_a_sources import ROOM, TODAY, upload
from tests.integration.db.test_fx_m6evt_events import rows
from tests.integration.db.test_pr2fix_int import design_a as design_a


def test_range_end_conflict_loses_hold(seeded_db):
    first, _ = upload("- 겨울캠프: 2026-12-23~2026-12-24", kind="schedule")
    assert entry.run_source("event_check", first["id"])
    second, _ = upload("- 겨울캠프: 2026-12-23~2026-12-25")
    assert second["status"] == "conflict_pending"
    assert entry.run_source("event_check", second["id"])
    check, = [r for r in rows(seeded_db, second) if r.work_type == "event_check"]
    assert (check.status, check.code) == ("held", "H1"), "[TEST] 기간 끝 충돌의 H1이 사라졌어요"
    assert {f["date"] for f in check.facts} == {"2026-12-23", "2026-12-24", "2026-12-25"}
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'")) == 1
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE code='H1'")) == 1
    before = rows(seeded_db, second)
    assert entry.run_source("event_check", second["id"])
    assert rows(seeded_db, second) == before


@pytest.mark.parametrize("invalid", ["2026-12-32(목)", "12/32(목)"])
def test_invalid_occurrence_key_shift_duplicates(seeded_db, invalid):
    first, _ = upload(f"- 숲체험: {invalid}")
    assert entry.run_source("event_check", first["id"])
    with seeded_db.connect() as conn:
        before = conn.execute(pii_json("""
            SELECT id,event_key,facts FROM event_checks WHERE has_conflict AND resolved_at IS NULL
        """, reads=('event_checks.event_key', 'event_checks.facts'))).all()
    second, _ = upload(f"- 숲체험: 2026-12-23(수)\n- 숲체험: {invalid}", kind="schedule")
    assert entry.run_source("event_check", second["id"])
    with seeded_db.connect() as conn:
        after = conn.execute(pii_json("""
            SELECT id,event_key,facts FROM event_checks WHERE has_conflict AND resolved_at IS NULL
        """, reads=('event_checks.event_key', 'event_checks.facts'))).all()
        fixes = conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'"))
    assert len(after) == fixes == 1, "[TEST] 날짜 오류 정정이 회차 이름 때문에 중복됐어요"
    assert after == before
    checks = [r for r in rows(seeded_db, second) if r.work_type == "event_check"]
    assert [(r.payload["event_key"], r.status, r.code) for r in checks] == [
        ("숲체험 · 1회", "done", None), ("숲체험 · 2회", "held", "H1")]
    snapshot = rows(seeded_db, second)
    assert entry.run_source("event_check", second["id"])
    assert rows(seeded_db, second) == snapshot


def test_legacy_range_response_and_replay(seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    first, _ = upload("- 겨울캠프: 2026-12-23~2026-12-24", kind="schedule")
    second, created = upload("- 겨울캠프: 2026-12-23~2026-12-25")
    expected = dict(id=second["id"], title="[TEST] 안내.txt", doc_type="notice", visibility="all",
                    classroom_ids=[ROOM], effective_from=TODAY, effective_to=None, status="conflict_pending",
                    ingest_status="succeeded", supersedes_id=None, chunk_count=1, error=None,
                    conflicts=[dict(label="겨울캠프", kind="date", value="2026-12-23~2026-12-25", location="본문",
                                    other_document_id=str(first["id"]), other_document_title="[TEST] 안내.txt",
                                    other_location="본문", other_value="2026-12-23~2026-12-24")])
    assert created and ingest.view(second) == expected
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    again, created = upload("- 겨울캠프: 2026-12-23~2026-12-25")
    assert not created and ingest.view(again) == expected
    assert not entry.run_source("event_check", second["id"])
    with seeded_db.connect() as conn:
        for table in ("agent_dispatch", "event_checks", "agent_reviews", "agent_holds"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
