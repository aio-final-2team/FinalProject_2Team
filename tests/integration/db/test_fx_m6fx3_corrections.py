"""[TEST] 회차 추가 뒤에도 같은 날짜의 미결 정정은 하나만 유지한다."""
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


@pytest.mark.parametrize("repeated", [False, True])
def test_new_occurrence_duplicates_existing_correction(seeded_db, repeated):
    body = "- 겨울공연: 2026-12-24(금)"
    if repeated:
        body += "\n- 겨울공연: 2026-12-28(화)"
    first, _ = upload(body)
    assert entry.run_source("event_check", first["id"])
    with seeded_db.connect() as conn:
        before = sorted(conn.execute(pii_json("""
            SELECT id,event_key,facts FROM event_checks
            WHERE has_conflict AND resolved_at IS NULL
        """, reads=('event_checks.event_key', 'event_checks.facts'))).all(), key=lambda row: row.event_key)
    assert len(before) == 1 + repeated
    body = "- 겨울공연: 2026-12-21(월)\n- 겨울공연: 2026-12-24(목)"
    if repeated:
        body += "\n- 겨울공연: 2026-12-28(월)"
    second, _ = upload(body, kind="schedule")
    assert entry.run_source("event_check", second["id"])
    checks = [r for r in rows(seeded_db, second) if r.work_type == "event_check"]
    with seeded_db.connect() as conn:
        after = sorted(conn.execute(pii_json("""
            SELECT id,event_key,facts FROM event_checks
            WHERE has_conflict AND resolved_at IS NULL
        """, reads=('event_checks.event_key', 'event_checks.facts'))).all(), key=lambda row: row.event_key)
        fixes = conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'"))
    assert after == before, "[TEST] 같은 날짜 정정이 회차 이름 때문에 중복됐어요"
    assert fixes == len(before)
    assert checks[0].payload["event_key"] == "겨울공연 · 1회"
    assert checks[0].code is None and checks[0].status == "done"
    assert all(r.code == "H1" and r.status == "held" for r in checks[1:])
    original = rows(seeded_db, second)
    assert entry.run_source("event_check", second["id"])
    assert rows(seeded_db, second) == original


def test_invalid_date_holds_only_its_own_occurrence(seeded_db):
    doc, _ = upload("- 숲체험: 2026-12-23(수)\n- 숲체험: 2026-12-32(목)")
    assert entry.run_source("event_check", doc["id"])
    checks = [r for r in rows(seeded_db, doc) if r.work_type == "event_check"]
    assert [(r.payload["event_key"], r.status, r.code) for r in checks] == [
        ("숲체험 · 1회", "done", None), ("숲체험 · 2회", "held", "H1")]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE purpose='correction'")) == 1


@pytest.mark.parametrize("last", ["2026-12-32(목)", "2026-12-28(월)"])
def test_legacy_repeated_document_response_and_replay(seeded_db, monkeypatch, last):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    body = f"- 숲체험: 2026-12-23(수)\n- 숲체험: {last}"
    doc, created = upload(body)
    expected = dict(id=doc["id"], title="[TEST] 안내.txt", doc_type="notice", visibility="all",
                    classroom_ids=[ROOM], effective_from=TODAY, effective_to=None, status="active",
                    ingest_status="succeeded", supersedes_id=None, chunk_count=1, conflicts=[], error=None)
    assert created and ingest.view(doc) == expected
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    again, created = upload(body)
    assert not created and ingest.view(again) == expected
    assert not entry.run_source("event_check", doc["id"])
    with seeded_db.connect() as conn:
        for table in ("event_checks", "agent_dispatch", "agent_reviews"):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
