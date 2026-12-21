"""[TEST] 아이별 마감 접수와 실제 측정 경로의 빈 마감·정정 회귀."""

from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text
from app.core.pii_fields import pii_json

from app.api.schemas.actions import NoteBatchIn
from app.core import users
from app.core.errors import ApiError
from app.mock import seed
from app.modules.daily_notes import notes, review, runner
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_daily_notes_runner import teacher as teacher
from tests.integration.db.test_fx_m6w7_close import DAY, ROOM, originals, record, sent as sent, signal
from tests.integration.db.test_pr2fix_b import design
from tools.eval_compare import real


def test_second_child_closing_is_not_a_retransmission(db_client, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    actor = users.get_user(seed.TEACHER)
    second = seed.demo_id("503")
    with seeded_db.begin() as conn:
        record(conn, "[TEST] 첫 아이 열매를 세었어요", child=seed.CHILD)
        record(conn, "[TEST] 둘째 아이 종이배를 접었어요", child=second)
    key = signal(actor, child=seed.CHILD)
    with seeded_db.connect() as conn:
        first = conn.execute(pii_json('SELECT * FROM daily_notes WHERE input_id=:id', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')), dict(id=key)).one()
    assert signal(actor, child=second) == key
    with seeded_db.connect() as conn:
        assert conn.execute(pii_json('SELECT * FROM daily_notes WHERE id=:id', reads=('daily_notes.content', 'daily_notes.ai_original', 'daily_notes.open_checks')), dict(id=first.id)).one() == first
        rows = conn.execute(pii_json('SELECT child_id,content FROM daily_notes WHERE input_id=:id', reads=('daily_notes.content',)), dict(id=key)).all()
        assert {r.child_id for r in rows} == {seed.CHILD, second}
        assert all(("종이배" in str(r.content)) == (r.child_id == second) for r in rows)
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE daily_note_id IS NOT NULL")) == 2
        assert conn.scalar(text("SELECT count(*) FROM cards WHERE subject_id=:id"), dict(id=key)) == 1
        before = conn.execute(text("SELECT * FROM agent_dispatch ORDER BY id")).all()
    assert signal(actor, child=seed.CHILD) == signal(actor, child=second) == key
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT * FROM agent_dispatch ORDER BY id")).all() == before


@pytest.mark.parametrize("first_has_memo", [False, True])
def test_busy_child_closing_rejects_new_child_then_accepts_retry(db_client, seeded_db, monkeypatch, first_has_memo):
    design(monkeypatch, "a")
    actor, second = users.get_user(seed.TEACHER), seed.demo_id("503")
    with seeded_db.begin() as conn:
        if first_has_memo:
            record(conn, "[TEST] 열매를 세었어요")
        record(conn, "[TEST] 종이배를 접었어요", child=second)
    first, _ = notes.draft(actor, NoteBatchIn(classroom_id=ROOM, note_date=DAY), BackgroundTasks(),
                            closing=True, child_id=seed.CHILD)
    with pytest.raises(ApiError) as exc:
        signal(actor, child=second)
    assert exc.value.status == 409
    runner.run_daily_note_drafts(first["input_id"])
    assert signal(actor, child=second) == first["input_id"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM daily_notes WHERE child_id=:child"), dict(child=second)) == 1
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE code='H5'")) == int(not first_has_memo)


def stage(activities=None, child=seed.CHILD):
    return SimpleNamespace(classroom_id=str(ROOM), child_id=str(child) if child else None,
                           today=DAY, activities=activities, activity_items=[])


def test_measurement_empty_closing_is_received(db_client, seeded_db, monkeypatch):
    design(monkeypatch, "a")
    key = real._close(stage(), users.get_user(seed.TEACHER))
    assert key is not None, "빈 마감이 측정에서 버려졌어요"
    with seeded_db.connect() as conn:
        assert review.active(conn, key)
        row = conn.execute(text("SELECT r.kind,r.child_id,h.code FROM agent_reviews r JOIN agent_holds h "
                                "ON h.dispatch_id=r.dispatch_id WHERE r.incident_id=:id"), dict(id=key)).one()
        assert (row.kind, row.child_id, row.code) == ("needs_info", seed.CHILD, "H5")


def test_measurement_sent_activity_creates_private_revision(sent, seeded_db):
    key, note = sent
    before = originals(seeded_db, key)
    assert real._close(stage("[TEST] 새 활동 소식"), users.get_user(seed.TEACHER)) == key
    with seeded_db.connect() as conn:
        rid = conn.scalar(text("SELECT review_id FROM daily_note_revisions WHERE note_id=:note"), dict(note=note))
        assert rid is not None
        step = dict(sources=[], classifications={}, dispatches=[], handoffs=[], holds=[], escalations=[], reports=[], cards=[])
        real._read(conn, step, SimpleNamespace(id="[TEST]정정", version=1), [], str(seed.CHILD), real._Staff())
        card, = step["cards"]
        assert "새 활동 소식" in str(card["draft"]["content"])
    assert "새 활동" in str(notes.revision(users.get_user(seed.TEACHER), rid)["content"])
    assert originals(seeded_db, key) == before
    assert real._close(stage("[TEST] 새 활동 소식"), users.get_user(seed.TEACHER)) is None


def test_existing_http_draft_replay_and_empty_validation_stay_unchanged(sent, db_client, seeded_db, monkeypatch):
    key, _ = sent
    before = originals(seeded_db, key)
    for path in ("legacy", "a"):
        design(monkeypatch, path)
        body = dict(classroom_id=str(ROOM), note_date=str(DAY))
        result = db_client.post(BASE + "/daily-notes/drafts", headers=auth(seed.TEACHER),
                                json=dict(body, activities="[TEST] 새 활동", supplies=""))
        assert result.status_code == 200
        assert result.json() == dict(input_id=str(key), draft_status="succeeded", error=None)
        assert db_client.post(BASE + "/daily-notes/drafts", headers=auth(seed.TEACHER), json=body).status_code == 422
    assert originals(seeded_db, key) == before
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM daily_note_revisions"))


def test_legacy_measurement_empty_and_sent_replay_stay_unchanged(sent, seeded_db, monkeypatch):
    key, _ = sent
    design(monkeypatch, "legacy")
    before = originals(seeded_db, key)
    actor = users.get_user(seed.TEACHER)
    assert real._close(stage(), actor) is None
    assert real._close(stage("[TEST] 새 활동"), actor) is None
    assert originals(seeded_db, key) == before
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM agent_dispatch"))
