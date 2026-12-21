"""[TEST] 기록 장부의 원인·대기 시간과 개인정보 정리 결과를 격리 DB에서 검증한다."""

import importlib.util
import json
import logging
import os
from pathlib import Path

import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query

from app.core.pii_fields import pii_text
from app.core.field_crypto import encrypt

from agents import llm
from app.api.schemas.bus import PositionIn
from app.core import log_policy, users
from app.maintenance import purge_withdrawn
from app.mock import seed
from app.modules.accounts import accounts
from app.modules.bus import bus
from app.modules.memories import memories
from tests.integration.db.test_mt_base_calls import INPUT, response, sdk as sdk, records


def test_price_and_measured_retries(seeded_db, sdk, monkeypatch):
    monkeypatch.setenv("LLM_PRICE_VERSION", "rates-20261201")
    ticks = iter([1, 1.25, 3, 3.8])
    monkeypatch.setattr(llm, "perf_counter", lambda: next(ticks), raising=False)
    sdk.chat.completions.create.side_effect = [TimeoutError(INPUT), type("RateLimitError", (Exception,), {})(INPUT),
                                               response()]
    llm.OpenAIModel("CHECKER", sleep=lambda _: None).json("system", INPUT)
    row, = records(seeded_db)
    assert row["price_version"] == "rates-20261201" and row.price_version != row.prompt_version
    assert row.retry_stats == {"TimeoutError": {"count": 1, "wait_ms": 250},
                               "RateLimitError": {"count": 1, "wait_ms": 800}}
    assert row.retries == 2 and row.detail is None


@pytest.mark.parametrize("idle", [False, True])
def test_bus_cleanup(seeded_db, idle):
    actor = users.get_user(seed.TEACHER)
    ride = bus.start(actor, seed.BUS_ROUTE, "inbound")["id"]
    bus.update(actor, ride, PositionIn(latitude=35.123456, longitude=127.123456))
    if idle:
        with seeded_db.begin() as c:
            c.execute(text("UPDATE bus_runs SET started_at=now()-interval '2 hours'"))
            c.execute(text("UPDATE bus_positions SET recorded_at=now()-interval '1 hour'"))
        assert bus.auto_end() == 1
    else:
        bus.update(actor, ride)
    with seeded_db.connect() as c:
        rows = dict(c.execute(event_query("SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE detail->>'run_id'=:ride"),
                              dict(ride=str(ride))).all())
    assert rows["completed"] == dict(run_id=str(ride), reason="idle" if idle else "manual")
    assert rows["checked"] == dict(rows["completed"], remaining_position_count=0)
    assert "35.123456" not in str(rows) and "127.123456" not in str(rows)


def test_account_purge_counts(seeded_db, caplog):
    caplog.set_level(logging.INFO)
    account = accounts.create_account("01044440000", INPUT, None, "fake-identity")
    with seeded_db.begin() as c:
        c.execute(text("UPDATE users SET account_id=:account WHERE id=:parent"), dict(account=account.id, parent=seed.PARENT))
        c.execute(text("""INSERT INTO class_photo_faces(org_id,feed_photo_id,box,det,decision,child_id)
            VALUES (:org,:photo,'[0,0,1,1]',1,'auto',:child)"""),
            dict(org=seed.ORG, photo=seed.demo_id("f04"), child=seed.CHILD))
    accounts.withdraw(account.id)
    assert "removed_tag_count=2" in caplog.text and "remaining_counts=" in caplog.text
    assert "'consents': 0" in caplog.text and "'guardians': 0" in caplog.text
    for private in (account.phone, INPUT, "fake-identity", str(account.id)):
        assert private not in caplog.text


def test_due_deleted_remaining(seeded_db, caplog):
    caplog.set_level(logging.INFO)
    with seeded_db.begin() as c:
        ids = dict(org=seed.ORG, teacher=seed.TEACHER, room=seed.CLASS_STAR, body=INPUT)
        child = c.scalar(text("""INSERT INTO children(org_id,classroom_id,display_name,withdrawn_at)
            VALUES (:org,:room,:pii_name,now()-interval '366 days') RETURNING id"""), dict(ids, pii_name=encrypt(INPUT, field='children.display_name')))
        c.execute(pii_text("""INSERT INTO memories(org_id,owner_id,kind,content,confirm_status,created_at)
            VALUES (:org,:teacher,'care_note',:body,'pending',now()-interval '15 days')""", writes={'body': 'memories.content'}), ids)
        c.execute(text("""INSERT INTO access_logs(action,resource_type,created_at)
            VALUES ('view','daily_note',now()-interval '731 days')"""))
    assert memories.expire_care_candidates() == 1
    log_policy.purge_expired()
    assert purge_withdrawn.purge_due(child) == 1
    with seeded_db.connect() as c:
        detail = c.execute(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE action='child_records_purged'")).scalar_one()
    assert detail["due"]["children"] == detail["deleted"]["children"] == 1
    assert not any(detail["remaining"].values())
    for target in ["access_logs", "care_note"]:
        assert f"target={target} due=1 deleted=1 remaining=0" in caplog.text
    assert INPUT not in str(detail) + caplog.text


def test_price_reference_and_repeated_cause(seeded_db, sdk, monkeypatch):
    monkeypatch.delenv("LLM_PRICE_VERSION", raising=False)
    monkeypatch.setenv("LLM_MODEL_CHECKER", "gpt-6-luna")
    ticks = iter([0, 0.4, 0.5, 1.1])
    monkeypatch.setattr(llm, "perf_counter", lambda: next(ticks))
    sdk.chat.completions.create.side_effect = [TimeoutError(INPUT), TimeoutError(INPUT), response()]
    llm.OpenAIModel("CHECKER", sleep=lambda _: None).json("system", INPUT)
    row, = records(seeded_db)
    assert row.price_version == "photos-2026-12-14"
    assert row.retry_stats == {"TimeoutError": {"count": 2, "wait_ms": 1000}}


def test_load_sampler_on_isolated_test_db():
    spec = importlib.util.spec_from_file_location("load_stats", Path("infra/team-server/load_stats.py"))
    stats = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stats)
    container = os.getenv("TEST_DB_CONTAINER", "")
    if not container.startswith("yuchion-test-pg-"):
        pytest.skip("[TEST] 전용 격리 컨테이너에서만 도커 통계를 읽는다")
    rows = stats.docker("stats", "--no-stream", "--no-trunc", "--format", "{{json .}}", container)
    row, = map(json.loads, rows)
    assert len(row["ID"]) == 64
    result = stats.summarize([[dict(row, Service="db")]], [])
    peak = result["db", row["ID"]]
    assert peak["memory_peak"] > 0 and peak["cpu_peak"] >= 0
    assert container not in str(result) and INPUT not in str(result)
