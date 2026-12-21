"""[TEST] 녹취 장애 보고 결정과 다른 연결의 반 이동·만료 정리를 겹친다."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta
from time import monotonic, sleep

import pytest
from sqlalchemy import text

from app.core import consultation_notes as core
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import notes
from tests.integration.api.test_a_review_api import decide
from tests.integration.db.test_a_schedule import booked as booked, recorded as recorded
from tests.integration.db.test_cards import auth
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_r2fix_d import listed
from tests.integration.db.test_r3fix_d import failure_report as failure_report


def state(conn, review):
    return conn.execute(text("""
        SELECT d.status, d.attempt,
               (SELECT count(*) FROM events WHERE action='checked' AND detail->>'review_id'=:review)
        FROM agent_reviews r JOIN agent_dispatch d ON d.id=r.dispatch_id WHERE r.id=CAST(:review AS uuid)
    """), dict(review=review)).one()


def wait_for_lock(conn, result):
    # 변경이 먼저 잠근 행을 결정 쪽에서 기다리는지 확인한다.
    deadline = monotonic() + 30
    while not result.done():
        if conn.scalar(text("""
            SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted
                           AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))
        """)):
            return True
        assert monotonic() < deadline
        sleep(0.05)
    return False


def during_change(conn, client, review, action, version=1):
    before = state(conn, review)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(decide, client, auth(seed.TEACHER), review, action, version)
        try:
            blocked = wait_for_lock(conn, result)
        finally:
            conn.commit()
        response = result.result(timeout=30)
    assert (response.status_code, state(conn, review)) == (404, before)
    assert blocked
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert review not in listed(client)


@pytest.mark.parametrize("action", ["confirm", "recheck"])
def test_child_moving_during_decision(seeded_db, db_client, failure_report, action):
    with seeded_db.connect() as conn:
        assert conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                            dict(room=seed.CLASS_SUN, child=seed.CHILD)).rowcount == 1
        during_change(conn, db_client, failure_report, action)


def age_recording(conn, recorded):
    assert conn.execute(text("UPDATE consultation_notes SET created_at=:old WHERE id=:id"),
                        dict(old=datetime.now(KST) - notes.KEEP - timedelta(days=1), id=recorded.source_id)).rowcount == 1


def test_cleanup_during_recheck(seeded_db, db_client, recorded, failure_report, monkeypatch):
    assert decide(db_client, auth(seed.TEACHER), failure_report).status_code == 200
    with seeded_db.connect() as conn:
        # 만료 시각 변경과 실제 삭제를 같은 미커밋 트랜잭션에 둬 다른 연결에는 아직 유효하게 보인다.
        age_recording(conn, recorded)
        monkeypatch.setattr(notes, "transaction", lambda: nullcontext(conn))
        assert len(notes.expire(datetime.now(KST) - notes.KEEP)) == 1
        during_change(conn, db_client, failure_report, "recheck", version=2)


def test_expired_before_cleanup(seeded_db, db_client, recorded, failure_report):
    with seeded_db.begin() as conn:
        age_recording(conn, recorded)
    result = decide(db_client, auth(seed.TEACHER), failure_report, "recheck")
    assert (result.status_code, failure_report in listed(db_client)) == (404, False)
    assert core.expire_unconfirmed() == 1


def test_recheck_protects_child_and_recording_until_commit(seeded_db, db_client, failure_report, monkeypatch):
    # 결정이 먼저 대상을 확인하고 마지막 사용자 검사에서 기다리게 한다.
    with ThreadPoolExecutor(1) as pool:
        with seeded_db.begin() as conn:
            conn.execute(text("SELECT id FROM users WHERE id=:id FOR NO KEY UPDATE"), dict(id=seed.TEACHER))
            result = pool.submit(decide, db_client, auth(seed.TEACHER), failure_report, "recheck")
            assert wait_for_lock(conn, result)
            assert conn.scalar(text("SELECT id FROM children WHERE id=:id FOR NO KEY UPDATE SKIP LOCKED"),
                               dict(id=seed.CHILD)) is None
            monkeypatch.setattr(notes, "transaction", lambda: nullcontext(conn))
            # 정리 기준을 녹취 뒤로 옮겨도 결정 중인 행은 건너뛴다.
            assert notes.expire(datetime.now(KST)) == []
        assert result.result(timeout=30).status_code == 200
    with seeded_db.connect() as conn:
        assert state(conn, failure_report) == ("open", 2, 1)
