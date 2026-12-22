"""[TEST] H2 뒤 담임의 같은 대본 재접수로 한 초안만 복구한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from agents import consultations
from app.core import config
from app.mock import seed
from app.modules.cards import commands
from tests.integration.db.test_cards import auth
from tests.integration.db.test_fx_win_summary import URL, summary as summary


@pytest.fixture(autouse=True)
def public_state_unchanged(db_client, seeded_db):
    def counts():
        with seeded_db.connect() as conn:
            return tuple(conn.scalar(text(f"SELECT count(*) FROM {table}")) for table in (
                "consultation_bookings", "requests", "request_messages", "cards", "approvals", "notifications"))
    before = counts()
    yield
    assert counts() == before


def send(db_client, summary):
    return db_client.post(URL, headers=auth(seed.TEACHER), json=summary)


def fail_once(db_client, summary, monkeypatch):
    analyze = Mock(side_effect=RuntimeError("[TEST] 비밀 대본이 든 일시 장애"))
    monkeypatch.setattr(consultations, "summarize", analyze)
    response = send(db_client, summary)
    assert response.status_code == 503 and "비밀" not in response.text
    return analyze


def recover(analyze):
    analyze.side_effect = None
    analyze.return_value = dict(summary="[TEST] 복구된 요약", parent_concerns=[], agreed_actions=[],
                                sensitive_mentions=[], follow_up_date=None)


def assert_saved_once(seeded_db):
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM consultation_notes")) == 1
        assert conn.scalar(text("SELECT count(*) FROM agent_reviews")) == 1
        assert conn.execute(text("SELECT seq,status FROM agent_dispatch ORDER BY seq NULLS FIRST")).all() == [
            (None, "done"), (1, "done")]
        hold, = conn.execute(text("SELECT code,released_by,released_at,reason FROM agent_holds"))
        assert hold.code == "H2" and hold.released_by == seed.TEACHER and hold.released_at
        assert "비밀" not in hold.reason
        note, = conn.execute(text("SELECT status,confirmed_by,booking_id FROM consultation_notes"))
        assert (note.status, note.confirmed_by, note.booking_id) == ("draft", None, None)


def test_summary_transient_failure_has_no_retry(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    recover(analyze)
    recovered = send(db_client, summary)
    assert recovered.status_code == 200, recovered.text
    assert send(db_client, summary).json() == recovered.json()
    assert analyze.call_count == 2
    detail = db_client.get(f"{URL}/{recovered.json()['source_id']}/summary", headers=auth(seed.TEACHER))
    assert detail.status_code == 200 and detail.json()["content"] == analyze.return_value
    assert_saved_once(seeded_db)


def test_repeated_h2_keeps_same_dispatch_until_recovery(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    assert send(db_client, summary).status_code == 503
    assert analyze.call_count == 2
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE released_at IS NULL")) == 1
        assert not conn.scalar(text("SELECT count(*) FROM consultation_notes"))
    recover(analyze)
    assert send(db_client, summary).status_code == 200
    assert_saved_once(seeded_db)


def test_retry_save_rollback_preserves_hold(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    recover(analyze)
    original = commands.save_review

    def fail_after_save(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("[TEST] 검토 저장 취소")

    monkeypatch.setattr(commands, "save_review", fail_after_save)
    assert send(db_client, summary).status_code == 500
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM agent_dispatch WHERE seq=1")) == "held"
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE released_at IS NULL")) == 1
        assert not conn.scalar(text("SELECT count(*) FROM consultation_notes"))
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews"))
    monkeypatch.setattr(commands, "save_review", original)
    assert send(db_client, summary).status_code == 200
    assert_saved_once(seeded_db)


def test_concurrent_retries_store_one_draft(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    recover(analyze)
    barrier = Barrier(2)

    def together(*args, **kwargs):
        barrier.wait(timeout=30)
        return analyze.return_value

    analyze.side_effect = together
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: send(db_client, summary), range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    assert analyze.call_count == 3
    assert_saved_once(seeded_db)


def test_retry_checks_scope_again_after_analysis(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    recover(analyze)

    def move(*args, **kwargs):
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE children SET classroom_id=:room WHERE id=:child"),
                         dict(room=seed.CLASS_SUN, child=seed.CHILD))
        return analyze.return_value

    analyze.side_effect = move
    assert send(db_client, summary).status_code == 404
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM consultation_notes"))
        assert not conn.scalar(text("SELECT count(*) FROM agent_reviews"))
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE released_at IS NULL")) == 1


def test_legacy_does_not_run_staff_retry(summary, db_client, seeded_db, monkeypatch):
    analyze = fail_once(db_client, summary, monkeypatch)
    recover(analyze)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    assert send(db_client, summary).status_code == 404
    analyze.assert_called_once()
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM consultation_notes"))
