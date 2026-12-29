"""[TEST] 발송이나 요청자 비활성화 뒤 도착한 재점검을 순회에서 마친다."""

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.photos import ports
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_daily_notes_runner import batch, draft, notes
from tests.integration.db.test_fx_qa24_fixtures import conflicting_supplies_notice
from tests.integration.db.test_pr2fix_b import analyze, design, teacher as teacher, upload
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_r2fix_e import recheck, reviews_for


def test_sent_batch_recheck_does_not_reopen_supplies_hold(db_client, seeded_db, monkeypatch):
    teacher = users.get_user(seed.TEACHER)
    headers = auth(teacher.id)
    conflicting_supplies_notice(seeded_db, monkeypatch)
    key = draft(db_client, headers, supplies="내일 별빛축제 수건").json()["input_id"]
    rows = reviews_for(teacher, key)
    assert len(rows) == 20 and all("H1" in row["reason"] for row in rows)
    recheck(teacher, rows[0])
    for note in notes(db_client, headers):
        response = db_client.patch(f"{BASE}/daily-notes/{note['id']}", headers=headers, json={
            "confirm": True, "resolved_checks": [check["id"] for check in note["open_checks"]]})
        assert response.status_code == 200, response.text
    assert db_client.post(f"{BASE}/daily-notes/send", headers=headers, json=batch()).json()["sent_count"] == 20
    now = datetime.now(KST)
    assert entry.sweep(now, "api") == 1
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT d.status, d.lease_until,
                   (SELECT count(*) FROM agent_holds WHERE dispatch_id=d.id AND released_at IS NULL),
                   (SELECT count(*) FROM agent_reviews WHERE dispatch_id=d.id AND status='done')
            FROM agent_dispatch d WHERE source_id=:key AND work_type='daily_note'
        """), dict(key=key)).one() == ("done", None, 0, 20)
    assert not reviews_for(teacher, key)
    assert entry.sweep(now + entry.INTERVAL, "api") == 0


@pytest.mark.parametrize("inactive", [True, False], ids=["inactive", "lost_classroom"])
def test_photo_recheck_hands_off_when_requester_loses_access(teacher, seeded_db, monkeypatch, inactive):
    design(monkeypatch, "a")
    pid = upload(teacher)
    analyze(monkeypatch, teacher, pid, seed.CHILD)
    row, = reviews_for(teacher, pid)
    recheck(teacher, row)
    with seeded_db.begin() as conn:
        if inactive:
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=teacher.id))
        else:
            conn.execute(text("DELETE FROM classroom_staff WHERE user_id=:id AND classroom_id=:room"),
                         dict(id=teacher.id, room=seed.CLASS_STAR))
    check = Mock(wraps=ports.photo_results)
    monkeypatch.setattr(ports, "photo_results", check)
    now = datetime.now(KST)
    assert [entry.sweep(now + timedelta(minutes=m), "api") for m in (0, 6, 12)] == [1, 0, 0]
    check.assert_not_called()
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT status, lease_until FROM agent_dispatch WHERE source_id=:id AND work_type='photo'
        """), dict(id=str(pid))).one() == ("escalated", None)
    director = users.get_user(seed.DIRECTOR)
    report, = [r for r in reviews_for(director, pid) if r["kind"] == "director_report"]
    recheck(director, report)
    assert entry.sweep(now + timedelta(minutes=18), "api") == 1
    check.assert_called_once()
    assert check.call_args.args[2].actor_id == director.id
