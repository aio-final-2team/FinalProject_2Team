"""[TEST] 사진과 알림장 검토가 처음 잡은 연결과 선점으로 공통 입구를 거친다."""

from unittest.mock import Mock

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.api.schemas.actions import NoteDraftIn
from app.mock import seed
from app.modules.daily_notes import notes, runner
from app.modules.orchestration import entry, store
from tests.integration.db.test_pr2fix_b import DAY, analyze, design, teacher as teacher, upload


def queue_notes(teacher):
    body = NoteDraftIn(classroom_id=seed.CLASS_STAR, note_date=DAY, activities="[TEST] 물감 놀이", supplies="")
    response, created = notes.draft(teacher, body, BackgroundTasks())
    key = response["input_id"]
    assert created and response == {"input_id": key, "draft_status": "queued", "error": None}
    return body, key


@pytest.mark.parametrize("kind", ["photo", "daily_note"])
def test_first_review_uses_claimed_connection_at_entry(teacher, seeded_db, monkeypatch, kind):
    design(monkeypatch, "a")
    key = upload(teacher) if kind == "photo" else queue_notes(teacher)[1]
    design(monkeypatch, "legacy")
    claims = []
    claim = store.claim

    def remember(conn, org, dispatch_id, until):
        current = claim(conn, org, dispatch_id, until)
        claims.append((conn, current, until))
        return current

    monkeypatch.setattr(store, "claim", remember)
    dispatch = Mock(wraps=entry.dispatch)
    monkeypatch.setattr(entry, "dispatch", dispatch)
    if kind == "photo":
        analyze(monkeypatch, teacher, key, seed.CHILD)
    else:
        runner.run_daily_note_drafts(key)

    assert dispatch.call_count == 1
    event, owners, root = dispatch.call_args.args
    options = dispatch.call_args.kwargs
    assert (event.source_kind, event.source_id) == (kind, key)
    assert options["parallel"] is False
    (conn, original, until), (worker_conn, item, deadline) = claims
    assert root is original and until == deadline == options["lease_until"]
    with owners.transaction() as active:
        assert active is conn is worker_conn
    with seeded_db.connect() as check:
        assert check.execute(text("""
            SELECT id, status, attempt FROM agent_dispatch WHERE incident_id=:key ORDER BY seq NULLS FIRST
        """), dict(key=key)).all() == [(root.dispatch_id, "done", 1), (item.dispatch_id, "done", 1)]
        reviews = check.execute(pii_json("""
            SELECT kind, card_id, daily_note_id, payload FROM agent_reviews WHERE incident_id=:key
        """, reads=('agent_reviews.payload',)), dict(key=key)).all()
    if kind == "photo":
        assert options["inputs"] == {"photo_ids": (key,)}
        review, = reviews
        assert review.kind == "needs_info" and review.payload["evidence_ids"] == [str(key)]
    else:
        assert options["inputs"]["close_inputs"][0]
        assert len(reviews) == 20 and all(r.kind == "daily_note" and r.card_id for r in reviews)
        assert len({r.card_id for r in reviews}) == 1
        assert len({r.daily_note_id for r in reviews if r.daily_note_id}) == 20


def test_legacy_note_draft_and_regeneration_after_switch(teacher, seeded_db, monkeypatch):
    design(monkeypatch, "legacy")
    body, key = queue_notes(teacher)
    design(monkeypatch, "a")
    dispatch = Mock(wraps=entry.dispatch)
    monkeypatch.setattr(entry, "dispatch", dispatch)
    runner.run_daily_note_drafts(key)
    done = {"input_id": key, "draft_status": "succeeded", "error": None}
    assert notes.draft(teacher, body, BackgroundTasks()) == (done, False)
    assert notes.regenerate(teacher, key, BackgroundTasks()) == dict(done, draft_status="queued", kept_edited=0)
    runner.run_daily_note_drafts(key)
    assert notes.draft(teacher, body, BackgroundTasks()) == (done, False)
    dispatch.assert_not_called()
    with seeded_db.connect() as conn:
        args = dict(key=key)
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:key"), args)
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:key"), args)
        assert conn.execute(text("""
            SELECT count(*), count(sent_at) FROM daily_notes WHERE input_id=:key
        """), args).one() == (20, 0)
        card = conn.execute(pii_json("""
            SELECT kind, status, assignee_id, draft FROM cards WHERE subject_type='daily_note_batch' AND subject_id=:key
        """, reads=('cards.draft',)), args).one()
        assert (card.kind, card.status, card.assignee_id) == ("daily_note", "pending", teacher.id)
        assert card.draft["summary"] == "반 알림장 확인" and card.draft["regenerated_by"] == str(teacher.id)
        assert card.draft["validation_result"] == "all_children_passed"
        assert card.draft["draft_started_at"] and card.draft["queue_wait_ms"] >= 0
