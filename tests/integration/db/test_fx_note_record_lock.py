"""[TEST] 회신 저장과 관찰 삭제를 별도 연결에서 실제로 경합시켜요."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from time import monotonic, sleep

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import scope
from app.modules.cards import commands as cards
from app.modules.daily_notes import ports as notes
from app.modules.daily_records import records
from app.modules.documents import reply_service
from tests.integration.db import test_a_reply as flow
from tests.integration.db.test_a_sources import ORG, PARENT
from tests.integration.db.test_care_read import Reader
from tests.integration.db.test_request_lock_timeout import cards_of

QUESTION, QUOTE = "[TEST] 오늘 친구랑 잘 지냈나요?", "같이 그림을 그렸어요"


@pytest.fixture
def observation_clock(monkeypatch):
    at = datetime.now(KST)
    monkeypatch.setattr(scope, "datetime", SimpleNamespace(now=lambda tz: at.astimezone(tz)))
    monkeypatch.setitem(globals(), "PARENT", replace(PARENT, today=at.date()))
    return at


@pytest.fixture
def observation(seeded_db, observation_clock):
    with seeded_db.begin() as conn:
        return conn.scalar(text("""
            INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id)
            VALUES (:org,:room,:child,:day,:body,:teacher) RETURNING id
        """), dict(org=ORG, room=PARENT.classroom_id, child=seed.CHILD, day=PARENT.today,
                   body=f"[TEST] {QUOTE}", teacher=seed.TEACHER))


def wait_for_blocker(conn, pid, future):
    until = monotonic() + 5
    while not future.done():
        if conn.scalar(text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))"), dict(pid=pid)):
            return True
        assert monotonic() < until, "[TEST] 관찰 경합이 제한 시간 안에 시작되지 않았어요"
        sleep(0.01)
    future.result()
    return False


def test_erasure_waits_until_reply_and_review_commit(seeded_db, observation, monkeypatch, observation_clock):
    with seeded_db.begin() as conn:
        rid = flow.start(conn, body=QUESTION)
        # 오늘 질문의 입력 시각도 관찰과 같은 한 번 잡은 시계로 준비해요.
        conn.execute(text("UPDATE request_messages SET created_at=:at WHERE request_id=:rid"),
                     dict(at=observation_clock, rid=rid))
    flow.model(monkeypatch, lambda data: dict(text=QUOTE, evidence=[
        dict(chunk_id=None, source="daily_record", record_id=str(observation), quote=QUOTE)]))
    save = cards.save_card
    blocked, deletion = [], []
    with seeded_db.connect() as other, ThreadPoolExecutor(1) as pool:
        pid = other.scalar(text("SELECT pg_backend_pid()"))
        other.rollback()

        def erase():
            with other.begin():
                other.execute(text("SET LOCAL lock_timeout='10s'"))
                assert records.erase(other, ORG, observation) == 1
                # 삭제가 허용된 시점에는 카드·검토·배정 상태가 한꺼번에 커밋돼 있어야 해요.
                return other.execute(text("""
                    SELECT c.draft,r.payload,d.status FROM cards c
                    JOIN agent_reviews r ON r.card_id=c.id JOIN agent_dispatch d ON d.id=r.dispatch_id
                    WHERE c.request_id=:rid AND c.kind='reply_draft'
                """), dict(rid=rid)).all()

        def before_save(conn, org, key, draft):
            if draft.kind == "reply_draft":
                assert draft.payload["evidence"][0]["record_id"] == str(observation)
                deleting = pool.submit(erase)
                deletion.append(deleting)
                blocked.append(wait_for_blocker(conn, pid, deleting))
            return save(conn, org, key, draft)

        monkeypatch.setattr(cards, "save_card", before_save)
        plan = {"care_sources": [dict(tool="child_records", quote=QUESTION, args=dict(date=str(PARENT.today)))]}
        flow.run(seeded_db, rid, Reader(plan))
        assert len(deletion) == 1
        visible = deletion[0].result(timeout=10)
    assert blocked == [True], "[TEST] 관찰 삭제가 회신 저장 커밋보다 먼저 끝났어요"
    draft, review, status = visible[0]
    assert draft["text"] == review["text"] == QUOTE and status == "done"
    card, = cards_of(seeded_db, rid)
    assert card["draft"]["record_evidence"][0]["record_id"] == str(observation)
    assert card["check_result"]["passed"] and card["status"] == "pending"
    with seeded_db.connect() as conn:
        assert conn.execute(text("SELECT body,deleted_at IS NOT NULL FROM daily_records WHERE id=:id"),
                            dict(id=observation)).one() == ("", True)


@pytest.mark.parametrize("commit", [True, False], ids=["delete-commits", "delete-rolls-back"])
def test_recheck_waits_for_existing_eraser(seeded_db, observation, commit):
    with seeded_db.begin() as conn:
        evidence = notes.child_records(conn, ORG, PARENT, PARENT.today)
    with seeded_db.connect() as checking, seeded_db.connect() as erasing, ThreadPoolExecutor(1) as pool:
        pid = checking.scalar(text("SELECT pg_backend_pid()"))
        checking.rollback()
        deleting = erasing.begin()
        erasing.execute(text("SET LOCAL lock_timeout='10s'"))
        assert records.erase(erasing, ORG, observation) == 1

        def verify():
            with checking.begin():
                checking.execute(text("SET LOCAL lock_timeout='10s'"))
                return reply_service._verify(checking, PARENT, "inquiry", evidence)

        result = pool.submit(verify)
        try:
            blocked = wait_for_blocker(erasing, pid, result)
        finally:
            deleting.commit() if commit else deleting.rollback()
        if commit:
            with pytest.raises(ValueError, match="개인 근거가 달라졌어요"):
                result.result(timeout=10)
        else:
            verified, = result.result(timeout=10)
            assert verified["record_id"] == str(observation) and verified["quote"] == f"[TEST] {QUOTE}"
    assert blocked, "[TEST] 재검증이 진행 중인 관찰 삭제를 기다리지 않았어요"


def test_candidate_read_does_not_lock_observation(seeded_db, observation):
    with seeded_db.begin() as reading, seeded_db.begin() as erasing:
        candidate, = notes.child_records(reading, ORG, PARENT, PARENT.today)
        assert candidate["record_id"] == str(observation)
        erasing.execute(text("SET LOCAL lock_timeout='1s'"))
        assert records.erase(erasing, ORG, observation) == 1


def test_failed_save_rollback_releases_observation(seeded_db, observation):
    with seeded_db.connect() as reading, seeded_db.connect() as erasing, ThreadPoolExecutor(1) as pool:
        pid = erasing.scalar(text("SELECT pg_backend_pid()"))
        erasing.rollback()
        saving = reading.begin()
        try:
            evidence = notes.child_records(reading, ORG, PARENT, PARENT.today)
            assert reply_service._verify(reading, PARENT, "inquiry", evidence)

            def erase():
                with erasing.begin():
                    erasing.execute(text("SET LOCAL lock_timeout='10s'"))
                    return records.erase(erasing, ORG, observation)

            deletion = pool.submit(erase)
            blocked = wait_for_blocker(reading, pid, deletion)
        finally:
            saving.rollback()
        assert deletion.result(timeout=10) == 1
    assert blocked, "[TEST] 저장 롤백 전 관찰 삭제가 먼저 끝났어요"
