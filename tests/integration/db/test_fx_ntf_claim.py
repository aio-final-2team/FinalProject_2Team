"""[TEST] 순회가 판단한 시도와 지연 작업 뒤 교사가 다시 연 시도를 구분한다."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from unittest.mock import Mock

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query

from app import worker
from app.core.schedule import KST
from app.mock import seed
from app.modules.consultations import preparation
from app.modules.orchestration import entry, store
from tests.integration.db.test_a_end_to_end import check, switch
from tests.integration.db.test_a_schedule import booked as booked
from tests.integration.db.test_r2fix_e import recheck, reviews_for
from tests.integration.db.test_request_lock_timeout import queued
from tests.integration.db.test_worker_db import eager_worker as eager_worker


def state(engine, bid):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT attempt,status,lease_until FROM agent_dispatch
            WHERE incident_id=:bid AND work_type='consult_prep'
        """), dict(bid=bid)).one()


def capture_job(monkeypatch, now):
    with monkeypatch.context() as patch:
        publish = Mock()
        patch.setattr(worker.agent_dispatch, "apply_async", publish)
        assert entry.sweep(now, "worker") == 1
        publish.assert_called_once()
        job, = publish.call_args.kwargs["args"]
        return job


def test_late_job_after_expiry_cannot_take_republished_attempt(eager_worker, monkeypatch):
    switch(monkeypatch, "a")
    rid, _ = queued("[TEST] 준비물이 궁금해요")
    now = datetime.now(KST) + entry.INTERVAL
    original = capture_job(monkeypatch, now)
    with eager_worker.begin() as conn:
        key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid"), dict(rid=rid))
        assert original == str(key)
        assert store.claim(conn, seed.ORG, key, now).attempt == 1

    switch(monkeypatch, "legacy")
    recovered = capture_job(monkeypatch, now + entry.INTERVAL)
    worker.agent_dispatch.delay(original).get()
    with eager_worker.connect() as conn:
        row = store.get_dispatch(conn, seed.ORG, key)
        assert (row["attempt"], row["status"], row["lease_until"]) == (2, "open", None)
    check(eager_worker, rid, "a", False)
    worker.agent_dispatch.delay(recovered).get()
    check(eager_worker, rid, "a", True)


@pytest.mark.parametrize("overlap,attempt", [
    ("before_run", 4), ("before_claim", 2), ("source_list", 2),
    ("duplicate_delivery", 2), ("duplicate_delivery", 3),
])
def test_sweep_cannot_take_next_recheck(eager_worker, booked, monkeypatch, caplog, overlap, attempt):
    bid, teacher = booked
    prepare = Mock(wraps=preparation.consult_prep)
    monkeypatch.setattr(preparation, "consult_prep", prepare)
    with eager_worker.begin() as conn:
        preparation.enqueue(conn, seed.ORG, bid)
    assert entry.run_source("consult_prep", bid)

    def reopen():
        review, = reviews_for(teacher, bid)
        recheck(teacher, review)

    now = datetime.now(KST)
    for previous in range(2, attempt):
        reopen()
        assert entry.sweep(now, "worker") == 1
        assert state(eager_worker, bid) == (previous, "done", None)
        now += entry.INTERVAL
    reopen()
    delayed = capture_job(monkeypatch, now)

    def finish_and_reopen():
        worker.agent_dispatch.delay(delayed).get()
        assert state(eager_worker, bid) == (attempt, "done", None)
        reopen()
        assert state(eager_worker, bid) == (attempt + 1, "open", None)

    later = now + entry.INTERVAL
    if overlap == "duplicate_delivery":
        finish_and_reopen()
        worker.agent_dispatch.delay(delayed).get()
    else:
        # 목록을 읽고 실행하기 직전 또는 배정 조회와 선점 사이에 지연 작업을 끝낸다.
        paused, resume = Event(), Event()
        pids = []
        dispatch, incident = entry.run_dispatch, entry._incident

        def pause():
            if not paused.is_set():
                paused.set()
                assert resume.wait(180)

        def before_run(*args, **kwargs):
            pause()
            return dispatch(*args, **kwargs)

        def before_claim(conn, row):
            pids.append(conn.scalar(text("SELECT pg_backend_pid()")))
            pause()
            return incident(conn, row)

        with monkeypatch.context() as patch, ThreadPoolExecutor(1) as pool:
            if overlap == "before_claim":
                patch.setattr(entry, "_incident", before_claim)
            else:
                patch.setattr(entry, "run_dispatch", before_run)
            if overlap == "source_list":
                pending = pool.submit(entry.run_source, "consult_prep", bid)
            else:
                pending = pool.submit(entry.sweep, later, "worker")
            try:
                assert paused.wait(180)
                finish_and_reopen()
                if overlap == "before_claim":
                    assert len(set(pids)) == 2
            finally:
                resume.set()
            if overlap == "source_list":
                assert pending.result(timeout=180) is True
            else:
                assert pending.result(timeout=180) == 1

    assert "step=agent_dispatch" not in caplog.text
    assert state(eager_worker, bid) == (attempt + 1, "open", None)
    assert prepare.call_count == attempt
    assert entry.sweep(later, "api") == 1
    assert state(eager_worker, bid) == (attempt + 1, "done", None)
    assert prepare.call_count == attempt + 1
    assert entry.sweep(later + entry.INTERVAL, "api") == 0
    with eager_worker.connect() as conn:
        records = conn.execute(event_query("""
            SELECT e.action,jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail
            FROM events e JOIN agent_dispatch d ON e.detail->>'dispatch_id'=d.id::text
            WHERE d.incident_id=:bid AND (e.action='agent_requeued' OR e.detail ? 'handoff_reason')
            ORDER BY e.id
        """), dict(bid=bid)).all()
        assert [(r.action, r.detail.get('attempt'), r.detail.get('handoff_reason')) for r in records] == [
            ("agent_requeued", n, None) for n in range(2, attempt + 2)]
