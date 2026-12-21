"""[TEST] 녹취 분석 장애 보고는 현재 상담 대상과 원본이 유효할 때만 처리한다."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from app.core import consultation_notes as core
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from tests.integration.api.test_a_review_api import decide
from tests.integration.db.test_a_schedule import booked as booked, recorded as recorded
from tests.integration.db.test_cards import auth
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_r2fix_d import listed


@pytest.fixture
def failure_report(db_client, recorded, monkeypatch):
    monkeypatch.setattr(core, "analyze", Mock(side_effect=RuntimeError("[TEST] 분석 장애")))
    assert entry.run_source("consult_summary", recorded.source_id)
    report, = listed(db_client).values()
    assert report["kind"] == "director_report" and "H2" in report["reason"]
    assert report["target"]["source_id"] == str(recorded.source_id)
    return report["id"]


def test_moved_child_blocks_recording_report(db_client, seeded_db, failure_report):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                     dict(room=seed.CLASS_SUN, child=seed.CHILD))
    visible = failure_report in listed(db_client)
    teacher = auth(seed.TEACHER)
    confirm = decide(db_client, teacher, failure_report)
    recheck = decide(db_client, teacher, failure_report, "recheck")
    assert (visible, confirm.status_code, recheck.status_code) == (False, 404, 404)


def test_expired_recording_report_cannot_reopen(db_client, seeded_db, recorded, failure_report):
    teacher = auth(seed.TEACHER)
    assert decide(db_client, teacher, failure_report).status_code == 200
    assert listed(db_client)[failure_report]["allowed_actions"] == ["recheck"]
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE consultation_notes SET created_at=now()-interval '8 days' WHERE id=:id"),
                     dict(id=recorded.source_id))
    assert core.expire_unconfirmed() == 1
    visible = failure_report in listed(db_client)
    result = decide(db_client, teacher, failure_report, "recheck", version=2)
    queued = entry.sweep(datetime.now(KST) + timedelta(minutes=6), "api")
    assert (visible, result.status_code, queued, failure_report in listed(db_client)) == (False, 404, 0, False)
    assert decide(db_client, teacher, failure_report).status_code == 404
