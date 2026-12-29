"""[TEST] 공통 순회의 실패 격리와 사람의 재점검 요청 처리."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text

from app.api.schemas.agent_reviews import ReviewDecision
from app.core import jobs, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation
from app.modules.daily_notes import supplies
from app.modules.orchestration import entry, review_actions
from app.modules.photos import class_photos, ports
from tests.integration.db.test_a_schedule import booked as booked
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_daily_notes_runner import draft, notes
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice
from tests.integration.db.test_pr2fix_b import analyze, design, revoke, teacher as teacher, upload as upload_photo
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def test_invalid_unassigned_report_does_not_block_sweep(seeded_db, monkeypatch):
    from agents import doc_compare
    from app.modules.documents import answer, menu_check

    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.DIRECTOR))
    rid, tasks = queued("[TEST] 아이가 다쳤어요")
    anyio.run(tasks)
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT status FROM agent_reviews WHERE incident_id=:id"), dict(id=rid)) == "unassigned"
        conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.DIRECTOR))
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.PARENT))
    now = datetime.now(KST)
    monkeypatch.setattr(answer, "graph_enabled", lambda: True)
    monkeypatch.setattr(menu_check, "extract", lambda **data: [menu_check.marker("empty")])
    monkeypatch.setattr(doc_compare, "compare", lambda *args, **kwargs: ([], []))
    from tests.integration import event_ledger
    event_ledger.use(monkeypatch)
    doc, _ = upload(f"- {EVENT}: {future_day()}")
    for i in range(2):  # 처음에 다 처리해서 다음 차례에는 남은 것이 없다
        assert bool(entry.sweep(now + i * entry.INTERVAL, "api")) is (i == 0)
        with seeded_db.connect() as conn:
            assert conn.execute(text("""
                SELECT work_type,status FROM agent_dispatch WHERE source_id=:id ORDER BY work_type
            """), dict(id=str(doc["id"]))).all() == [("doc_compare", "done"), ("event_read", "done"), ("menu_read", "done")]
        assert not cards_of(seeded_db, rid)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=seed.PARENT))
    entry.sweep(now + 2 * entry.INTERVAL, "api")
    report, = cards_of(seeded_db, rid)
    assert report["kind"] == "director_report"


def reviews_for(user, source):
    rows = review_actions.listing(user, None, None, 1, 100)["items"]
    return [r for r in rows if r["target"]["source_id"] == str(source)]


def recheck(user, row):
    assert "recheck" in row["allowed_actions"]
    review_actions.decide(user, row["id"], ReviewDecision(version=row["version"], action="recheck"))


@pytest.mark.parametrize("withdraw", [False, True])
def test_photo_recheck_after_face_assignment(teacher, monkeypatch, withdraw):
    design(monkeypatch, "a")
    pid = upload_photo(teacher)
    now = datetime.now(KST) + 4 * entry.INTERVAL
    assert entry.sweep(now, "api") == 0  # 최초 분석은 사진 작업자 몫이다.
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    class_photos.assign(teacher, pid, face["id"], seed.CHILD)
    row, = reviews_for(teacher, pid)
    recheck(teacher, row)
    assert not reviews_for(teacher, pid)[0]["allowed_actions"]
    design(monkeypatch, "legacy")
    if withdraw:
        revoke(seed.PARENT, "child_face")
    check = Mock(wraps=ports.photo_results)
    monkeypatch.setattr(ports, "photo_results", check)
    assert entry.sweep(now, "api") == 1
    check.assert_called_once()
    current, = reviews_for(teacher, pid)
    assert current["id"] == row["id"] and "recheck" in current["allowed_actions"]
    assert ("H4" in current["reason"]) == withdraw
    assert entry.sweep(now + entry.INTERVAL, "api") == 0


def test_photo_recheck_skips_replaced_version_and_accepts_director(teacher, monkeypatch):
    design(monkeypatch, "a")
    pid = upload_photo(teacher)
    face, = analyze(monkeypatch, teacher, pid, seed.CHILD)
    old, = reviews_for(teacher, pid)
    recheck(teacher, old)
    director = users.get_user(seed.DIRECTOR)
    class_photos.assign(director, pid, face["id"], seed.CHILD)
    current, = reviews_for(director, pid)
    assert current["id"] != old["id"]
    recheck(director, current)
    check = Mock(wraps=ports.photo_results)
    monkeypatch.setattr(ports, "photo_results", check)
    now = datetime.now(KST)
    assert entry.sweep(now, "api") == 2
    check.assert_called_once()
    assert check.call_args.args[2].actor_id == director.id
    assert "recheck" in reviews_for(director, pid)[0]["allowed_actions"]
    assert entry.sweep(now + entry.INTERVAL, "api") == 0


def test_one_recheck_restores_whole_daily_note_batch(db_client, seeded_db, monkeypatch):
    from tests.integration.db.test_cards import auth

    user = users.get_user(seed.TEACHER)
    headers = auth(user.id)
    conflicting_supplies_notice(seeded_db, monkeypatch)
    key = draft(db_client, headers, supplies="내일 별빛축제 수건").json()["input_id"]
    original = notes(db_client, headers)
    rows = reviews_for(user, key)
    assert len(rows) == 20 and all("H1" in r["reason"] for r in rows)
    recheck(user, rows[0])
    assert not any(r["allowed_actions"] for r in reviews_for(user, key))
    check = Mock(wraps=supplies.decide)
    monkeypatch.setattr(supplies, "decide", check)
    published = []
    monkeypatch.setattr(jobs, "publish", lambda job, key: published.append((job, key)))
    assert entry.sweep(datetime.now(KST) + 4 * entry.INTERVAL, "worker") == 1
    (job, dispatch_id), = published
    assert job == "agent_dispatch"
    entry.run_dispatch(dispatch_id)
    entry.run_dispatch(dispatch_id)
    check.assert_called_once()
    after = reviews_for(user, key)
    assert len(after) == 20 and all("recheck" in r["allowed_actions"] and "H1" in r["reason"] for r in after)
    assert notes(db_client, headers) == original


def test_consult_prep_recheck_tracks_each_attempt(seeded_db, booked, monkeypatch):
    bid, user = booked
    prepare = Mock(wraps=preparation.consult_prep)
    monkeypatch.setattr(preparation, "consult_prep", prepare)
    with seeded_db.begin() as conn:
        preparation.enqueue(conn, seed.ORG, bid)
    assert entry.run_source("consult_prep", bid)
    assert prepare.call_count == 1
    now = datetime.now(KST)
    for attempt in (2, 3):
        row, = reviews_for(user, bid)
        recheck(user, row)
        assert entry.sweep(now + timedelta(minutes=6 * (attempt - 1)), "api") == 1
        assert prepare.call_count == attempt
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT e.action,e.detail->'attempt',e.detail->>'handoff_reason'
            FROM events e JOIN agent_dispatch d ON e.detail->>'dispatch_id'=d.id::text
            WHERE d.incident_id=:id AND d.work_type='consult_prep'
              AND (e.action='agent_requeued' OR e.detail ? 'handoff_reason') ORDER BY e.id
        """), dict(id=bid)).all() == [("agent_requeued", 2, None), ("agent_requeued", 3, None)]
