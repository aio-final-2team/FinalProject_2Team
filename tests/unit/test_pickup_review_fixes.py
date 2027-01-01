"""[TEST] 하원 안내 검토(1~11번)의 단위 회귀 시험."""

from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import anyio
import pytest
from fastapi import BackgroundTasks
from pydantic import ValidationError

from app.api.schemas.requests import CareUpdateIn, MedicationIn, RequestCreateIn
from app.core import care as care_rules, config, jobs, pickup_notice as policy
from app.core.schedule import KST
from app.modules.requests import pickup_notice


def test_db_api_lifespan_runs_api_maintenance_not_mock_pickup(monkeypatch):
    """[TEST] 1번: DB + RUN_IN=api의 주기 점검이 mock 하원 점검이 아니라 run_api_maintenance를 불러요."""
    from app import main

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db", run_in="api"))
    monkeypatch.setattr(main, "settings", config.settings)

    async def noop_search():
        return None

    monkeypatch.setattr(main, "read_search_model", noop_search)
    monkeypatch.setattr("app.modules.daily_notes.runner.requeue_daily_note_drafts", lambda **kw: [])
    monkeypatch.setattr(jobs, "API_MAINTENANCE_INTERVAL", 0)

    calls = []
    tick = anyio.Event()

    def api_maint():
        calls.append("api")
        if len(calls) >= 2:
            tick.set()

    def mock_pickup(*, mode="db"):
        calls.append(f"pickup:{mode}")
        tick.set()

    monkeypatch.setattr(jobs, "run_api_maintenance", api_maint)
    monkeypatch.setattr(jobs, "run_pickup_maintenance", mock_pickup)

    async def run():
        async with main.lifespan(main.app):
            with anyio.fail_after(2):
                await tick.wait()

    anyio.run(run)
    assert calls[:2] == ["api", "api"], calls
    assert not any(c.startswith("pickup:mock") for c in calls), calls


@pytest.mark.parametrize(
    "value",
    ["1포 - 2포", "5 ml - 10 ml", "1회 - 5ml", "하루 3회 - 1포", "1−2ml", "1포 − 2포", "반포 - 1포"],
)
def test_medication_ranges_and_separators_are_allowed_on_parent_input(value):
    """[TEST] 2번: 정상 범위·구분 표기는 보호자 입력에서 막지 않아요."""
    from app.core.medication_format import medication_problem

    assert medication_problem({"medication_dose": value}) is None
    MedicationIn(medication_dose=value)
    CareUpdateIn(version=1, medication_dose=value)
    RequestCreateIn(
        client_request_id="[TEST] med-range",
        type="medication",
        body="[TEST] 약 부탁",
        child_id=uuid4(),
        medication_dose=value,
    )


@pytest.mark.parametrize("value", ["-5ml", "0ml", "−5ml", "약 -5ml", "-5ml씩", "- 5ml", "0"])
def test_negative_or_zero_dose_is_still_blocked_on_parent_input(value):
    """[TEST] 2번: 음수·0 양은 보호자가 새로 적을 때 계속 막아요."""
    for schema, extra in [(MedicationIn, {}), (CareUpdateIn, {"version": 1})]:
        with pytest.raises(ValidationError):
            schema(**extra, medication_dose=value)


@pytest.mark.parametrize(
    "dose",
    ["1포 - 2포", "5 ml - 10 ml", "1−2ml", "-5ml", "0ml", "−5ml", "약 -5ml", "-5ml씩", "체중 -2kg 기준 5ml"],
)
@pytest.mark.parametrize("decision,status", [("confirm", "received"), ("complete", "assigned")])
def test_stored_medication_ranges_stay_open_but_negative_or_zero_needs_correction(dose, decision, status):
    """[TEST] 정상 범위는 유지하지만 실제 음수·0을 투약 완료로 기록하지 않아요."""
    care = care_rules.care_view(
        [],
        "medication",
        {"medication_name": "[TEST] 시럽", "medication_dose": dose, "medication_time": "점심 먹고"},
    )
    care["confirmed_at"] = "2026-12-30" if status == "assigned" else None
    expected = "assigned" if decision == "confirm" else "completed"
    from app.core.errors import ApiError

    body = SimpleNamespace(decision=decision, version=1, pickup_guardian_id=None)
    if dose in {"-5ml", "0ml", "−5ml", "약 -5ml", "-5ml씩", "체중 -2kg 기준 5ml"}:
        with pytest.raises(ApiError):
            care_rules.check_decision("medication", status, care, body)
    else:
        assert care_rules.check_decision("medication", status, care, body) == expected


def test_pickup_enqueue_isolates_unexpected_exceptions_from_other_tasks(monkeypatch):
    """[TEST] 3번: 하원 대조가 예상 밖 예외를 내도 같은 묶음의 다른 날과 뒤 백그라운드 작업이 계속 돌아요."""
    seen = []

    def boom_first(request_id, *, mode="db", **kw):
        seen.append(str(request_id))
        if request_id == first:
            raise RuntimeError("[TEST] db failure")
        return True

    monkeypatch.setattr(pickup_notice, "read", boom_first)
    first, second = uuid4(), uuid4()
    tasks = BackgroundTasks()
    pickup_notice.enqueue(tasks, [first, second], mode="mock")
    tasks.add_task(lambda: seen.append("after"))

    anyio.run(tasks)
    assert seen == [str(first), str(second), "after"]


def test_decorate_hides_pending_when_supervisor_model_is_off(monkeypatch):
    """[TEST] 4번: AI 모델 설정이 비어 있으면 60초가 지나도 pending을 띄우지 않아요."""
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    at = datetime(2026, 12, 30, 12, 0, tzinfo=KST)
    current = {
        "version": 1,
        "care_date": at.date(),
        "pickup_guardian_id": "g1",
        "pickup_name": "김아빠",
        "pickup_relation": "father",
        "care_checks": [],
        "field_edits": [],
        "last_word": None,
    }
    decorated = policy.decorate("pickup", {}, dict(current), created_at=at - timedelta(hours=2), at=at)
    assert decorated["pickup_notice"] is None
    assert policy.CHECK not in decorated["care_checks"]

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    decorated_on = policy.decorate("pickup", {}, dict(current), created_at=at - timedelta(hours=2), at=at)
    assert decorated_on["pickup_notice"]["state"] == "pending"
    assert policy.CHECK in decorated_on["care_checks"]


def test_token_ignores_version_bumps_without_person_date_or_message_change():
    """[TEST] 6번: 시각만 고쳐 version이 올라도 token은 그대로고, 새 글·사람·날짜가 바뀌면 달라져요."""
    base = {
        "version": 1,
        "care_date": datetime(2026, 12, 30, tzinfo=KST).date(),
        "pickup_guardian_id": "g1",
        "pickup_name": "김아빠",
        "pickup_relation": "father",
        "last_word": None,
    }
    assert policy.token({**base, "version": 2}) == policy.token(base)
    assert policy.token({**base, "version": 2, "last_word": {"message_id": 10}}) != policy.token(base)
    assert policy.token({**base, "pickup_name": "김엄마"}) != policy.token(base)
    assert policy.token({**base, "care_date": base["care_date"] + timedelta(days=1)}) != policy.token(base)


def test_failure_cap_becomes_terminal_and_unclear():
    """[TEST] 9번: 연결 실패 상한을 넘기면 terminal이고 unclear로 보여요."""
    assert policy.terminal({"state": "failed", "failures": policy.FAILURE_LIMIT - 1}) is False
    assert policy.terminal({"state": "failed", "failures": policy.FAILURE_LIMIT}) is True
    assert policy.terminal({"state": "failed", "failures": 50}) is True
    at = datetime(2026, 12, 30, 12, 0, tzinfo=KST)
    current = {
        "version": 1,
        "care_date": at.date(),
        "pickup_guardian_id": "g1",
        "pickup_name": "김아빠",
        "pickup_relation": "father",
        "care_checks": [],
        "field_edits": [],
        "last_word": None,
    }
    detail = {
        policy.READ: {
            "token": policy.token(current),
            "input_version": policy.INPUT_VERSION,
            "state": "failed",
            "failures": 50,
        }
    }
    decorated = policy.decorate("pickup", detail, dict(current), created_at=at - timedelta(hours=2), at=at)
    assert decorated["pickup_notice"]["state"] == "unclear"


def test_worker_sweep_runs_pickup_notice_last(monkeypatch):
    """[TEST] 3·10번: 워커 주기 점검에서 pickup_notice는 다른 중요 점검 뒤에 돌아요."""
    from app import worker

    monkeypatch.setattr(worker, "enabled", lambda: True)
    order = []
    monkeypatch.setattr(jobs, "isolated_step", lambda name, run: order.append(name) or [])
    worker.sweep()
    assert "pickup_notice" in order
    assert order[-1] == "pickup_notice", order


def test_patch_switches_pickup_method_between_person_and_bus():
    """[TEST] 열린 하원 카드의 말로 고치기가 통학버스↔직접 하원 전환을 반영해요."""
    from datetime import date
    from app.core import parent_ask

    today = date(2026, 12, 30)
    pending_person = {
        "text": "오늘 아빠가 4시에 데리러 가요",
        "sends": [{
            "type": "pickup",
            "body": "오늘 아빠가 4시에 데리러 가요",
            "date": str(today),
            "care": {"pickup_name": "김아빠", "pickup_relation": "아빠", "pickup_time": "16:00"},
            "registered_person_chosen": True,
        }],
    }
    to_bus = parent_ask.validate_many(
        {"send": [], "patches": [{"id": "0", "care": {"pickup_method": "bus"}}]},
        today, text="[TEST] 통학버스로 바꿔 주세요", pending=pending_person,
    )["sends"][0]
    assert to_bus["care"] == {"pickup_time": "16:00", "pickup_method": "bus"}
    assert "registered_person_chosen" not in to_bus

    pending_bus = {
        "text": "통학버스로 하원해요",
        "sends": [{"type": "pickup", "body": "통학버스로 하원해요", "date": str(today), "care": {"pickup_method": "bus"}}],
    }
    to_person = parent_ask.validate_many(
        {"send": [], "patches": [{"id": "0", "care": {"pickup_method": "person", "pickup_relation": "엄마"}}]},
        today, text="[TEST] 엄마가 직접 갈게요", pending=pending_bus,
    )["sends"][0]
    assert to_person["care"] == {"pickup_method": "person", "pickup_relation": "엄마"}
