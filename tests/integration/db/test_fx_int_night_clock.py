"""[TEST] 실제 상담 근거 시험을 KST 자정 전후 시계에서도 실행해요."""

from datetime import datetime

import pytest

from app.core.schedule import KST
from tests.integration.db import test_a_schedule as schedule_tests
from tests.integration.db import test_fx_cns_preparation as preparation_tests

shared_booked = schedule_tests.booked


@pytest.fixture(params=[(0, 5), (23, 50)], ids=["after_midnight", "before_midnight"])
def wall_clock(request, monkeypatch):
    at = datetime.now(KST).replace(hour=request.param[0], minute=request.param[1], second=0, microsecond=0)

    class WallClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz) if tz else at.replace(tzinfo=None)

    # 제품·DB 시계는 그대로 두고 예약 픽스처와 시험 입력의 실제 호출 시각만 바꿔요.
    monkeypatch.setattr(schedule_tests, "datetime", WallClock)
    monkeypatch.setattr(preparation_tests, "datetime", WallClock)


@pytest.fixture
def booked(wall_clock, shared_booked):
    return shared_booked


def test_private_evidence_at_midnight(db_client, seeded_db, booked, monkeypatch):
    preparation_tests.test_private_evidence_reaches_only_current_booking_teacher(
        db_client, seeded_db, booked, monkeypatch)


@pytest.fixture
def crossing_clock(monkeypatch):
    from dataclasses import replace
    from datetime import timedelta
    from types import SimpleNamespace

    from app.modules.orchestration import scope
    from tests.integration.db import test_a_reply as flow
    from tests.integration.db import test_a_sources as sources
    from tests.integration.db import test_fx_note_record_lock as locking
    from tests.integration.db import test_fx_pii_law_candidates as law

    # 수집은 어제, 실행은 오늘인 CI를 재현해요. DB의 current_date는 실제 오늘이에요.
    before = datetime.now(KST).replace(hour=23, minute=59, second=0, microsecond=0) - timedelta(days=1)
    after = before + timedelta(minutes=2)
    clock = SimpleNamespace(at=before, phases=[])

    class CrossingClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.at.astimezone(tz) if tz else clock.at.replace(tzinfo=None)

    monkeypatch.setattr(locking, "PARENT", replace(locking.PARENT, today=before.date()))
    monkeypatch.setattr(sources, "PARENT", replace(sources.PARENT, today=before.date()))
    monkeypatch.setattr(law, "SCOPE", replace(law.SCOPE, today=before.date()))
    monkeypatch.setattr(scope, "datetime", CrossingClock)
    monkeypatch.setattr(locking, "datetime", CrossingClock, raising=False)
    monkeypatch.setattr(law, "datetime", CrossingClock)
    run, candidates = flow.run, law.reply._candidates

    def advance():
        clock.phases.append((clock.at, after))
        clock.at = after

    def run_after_midnight(*args, **kwargs):
        advance()
        return run(*args, **kwargs)

    def candidates_after_midnight(*args, **kwargs):
        advance()
        return candidates(*args, **kwargs)

    monkeypatch.setattr(flow, "run", run_after_midnight)
    monkeypatch.setattr(law.reply, "_candidates", candidates_after_midnight)
    return clock


@pytest.mark.parametrize("case", ["expired", "erasure", "deleted", "retained"])
def test_prepared_before_and_executed_after_midnight(seeded_db, monkeypatch, crossing_clock, case):
    from tests.integration.db import test_fx_note_record_lock as locking
    from tests.integration.db import test_fx_pii_law_candidates as law
    from tests.integration.db import test_r2fix_f as saving

    if case == "expired":
        law.test_law_id_does_not_bypass_source_scope(seeded_db, "expired", law.law_scope.__wrapped__())
    elif case == "erasure":
        at = locking.observation_clock.__wrapped__(monkeypatch)
        observation = locking.observation.__wrapped__(seeded_db, at)
        locking.test_erasure_waits_until_reply_and_review_commit(seeded_db, observation, monkeypatch, at)
    else:
        at = locking.observation_clock.__wrapped__(monkeypatch)
        saving.test_observation_at_save(seeded_db, monkeypatch, case == "deleted", at)
    assert crossing_clock.phases
    before, after = crossing_clock.phases[0]
    assert (before.hour, before.minute) == (23, 59)
    assert (after.hour, after.minute) == (0, 1) and after.date() > before.date()
