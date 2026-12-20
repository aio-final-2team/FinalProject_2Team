"""[TEST] 실패 배정의 자동 보고와 미배정 추가 글 알림을 함께 확인한다."""

from datetime import datetime

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import WorkItem
from app.modules.requests import commands
from tests.integration.db.test_fx_ntf_followup import set_active
from tests.integration.db.test_pr2fix_int import evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_r4fix_b import reported as reported
from tests.integration.db.test_request_lock_timeout import cards_of, handoff_reasons


def failed_followup(db, rid, *, report, reason):
    set_active(db, seed.TEACHER, False)
    body = "[TEST] 상담 시간도 알려 주세요. 식단?"
    with db.begin() as conn:
        commands.append_message(conn, seed.ORG, rid, seed.PARENT, body)
        row = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL AND status='open'
        """), dict(id=rid)).mappings().one()
        event = entry._incident(conn, row)
        root = store.claim(conn, seed.ORG, row["id"], datetime.now(KST) + entry.INTERVAL)
        commands.save_classification(conn, seed.ORG, rid, {})
        items = (WorkItem(1, "inquiry", (0, len(body))),)
        if report:
            edge = body.index("식단")
            items = (WorkItem(1, "consultation", (0, edge)), WorkItem(2, "inquiry", (edge, len(body))))
        keys = store.register_items(conn, seed.ORG, root, items)
        claims = {key: store.claim(conn, seed.ORG, key, datetime.now(KST) + entry.INTERVAL) for key in keys}
    run = entry._Run(event, root, body, {})
    run.claims.update(claims)
    run.handoff(reason)
    with db.connect() as conn:
        assert conn.scalars(text("""
            SELECT status FROM agent_dispatch WHERE incident_id=:id AND input_version=:version AND seq IS NOT NULL
        """), dict(id=rid, version=event.input_version)).all() == ["failed"] * len(items)
    assert handoff_reasons(db, rid) == [reason] * len(items)
    return [c for c in cards_of(db, rid) if c["status"] != "rejected"]


@pytest.mark.parametrize("reason", ["ai_timeout", "ai_failed"])
def test_failed_human_report_owns_director_followup(db_client, seeded_db, reported, reason):
    active = failed_followup(seeded_db, reported, report=True, reason=reason)
    reply, = [c for c in active if c["kind"] == "reply_draft"]
    report, = [c for c in active if c["kind"] == "director_report"]
    assert reply["status"] == "unassigned" and report["status"] == "pending"
    with seeded_db.connect() as conn:
        item = conn.execute(text("""
            SELECT * FROM agent_dispatch WHERE incident_id=:id AND work_type='inquiry' AND status='failed'
        """), dict(id=reported)).mappings().one()
        reviews = entry.cards.reviews(conn, seed.ORG, item["id"])
        assert entry._unassigned_followup(conn, seed.ORG, item["id"], item, reviews) is None
    assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, report["id"])]


@pytest.mark.parametrize("reason", ["ai_timeout", "ai_failed"])
def test_failed_automatic_report_notification_recovers(db_client, seeded_db, reported, reason):
    set_active(seeded_db, seed.DIRECTOR, False)
    active = failed_followup(seeded_db, reported, report=True, reason=reason)
    assert [c["kind"] for c in active] == ["reply_draft"]
    assert not parent_notices(seeded_db, reported)
    set_active(seeded_db, seed.DIRECTOR, True)
    for _ in range(2):
        entry.sweep(datetime.now(KST), "api")
    report, = [c for c in cards_of(seeded_db, reported)
               if c["kind"] == "director_report" and c["status"] == "pending"]
    assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, report["id"])]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""
            SELECT count(*) FROM notifications WHERE request_id=:id AND kind='director_report' AND card_id=:card
        """), dict(id=reported, card=report["id"])) == 1


@pytest.mark.parametrize("reason", ["ai_timeout", "ai_failed"])
def test_failed_manual_reply_without_report_still_notifies(db_client, seeded_db, reported, reason):
    reply, = failed_followup(seeded_db, reported, report=False, reason=reason)
    assert reply["kind"] == "reply_draft" and reply["status"] == "unassigned"
    assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, reply["id"])]
