"""[TEST] 가림, API·브로커 대기, 부하 구간 통계는 값 대신 수치만 남긴다."""

import importlib.util
import logging
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import anyio
from fastapi import BackgroundTasks

from agents.guardrails.sensitive import mask_sensitive
from app import worker
from app.core import jobs

SECRET = "[TEST] private"


def test_mask_counts(caplog):
    caplog.set_level(logging.INFO)
    key = "abc12345-1234-1234-1234-123456789012"
    masked = mask_sensitive(f"{key} {SECRET} 010-1234-5678 test@example.com test@example.com")
    assert masked == f"{key} {SECRET} [전화번호] [이메일] [이메일]"
    assert "'phone': 1" in caplog.text and "'email': 2" in caplog.text
    assert "reference_damage_count=0" in caplog.text
    assert all(value not in caplog.text for value in (SECRET, key, "010-1234-5678", "test@example.com"))


def test_queue_publication_start_and_redelivery(monkeypatch, caplog):
    from celery.signals import before_task_publish, task_prerun
    from app.modules.requests import runner

    caplog.set_level(logging.INFO)
    ticks = iter([4.0, 4.125, 5.0, 5.25])
    monkeypatch.setattr(jobs, "time", lambda: next(ticks), raising=False)
    key, tasks, called = uuid4(), BackgroundTasks(), []
    monkeypatch.setattr(runner, "run_request", called.append)
    jobs.dispatch("request", key, tasks)
    anyio.run(tasks)
    assert called == [key]
    headers = {"task": worker.request_agent.name, "id": str(key), "retries": 1}
    before_task_publish.send(sender=headers["task"], headers=headers, body=[SECRET])
    request = SimpleNamespace(headers=headers, retries=1, delivery_info={"routing_key": "default", "redelivered": True})
    task = SimpleNamespace(name=headers["task"], request=request)
    task_prerun.send(sender=worker.request_agent, task=task, args=[SECRET])
    assert "queue=api job_kind=request queue_wait_ms=125 attempt=1" in caplog.text
    assert "queue=default job_kind=request_agent queue_wait_ms=250 attempt=2" in caplog.text
    assert "redelivered=True" in caplog.text
    assert SECRET not in caplog.text and str(key) not in caplog.text


def test_container_interval():
    path = Path(__file__).resolve().parents[2] / "infra/team-server/load_stats.py"
    spec = importlib.util.spec_from_file_location("load_stats", path)
    stats = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stats)
    samples = [[dict(Service="api", ID="abc", CPUPerc="12.1%", MemUsage="1GiB / 2GiB", Name=SECRET)],
               [dict(Service="api", ID="abc", CPUPerc="128%", MemUsage="950MiB / 2GiB", Name=SECRET)]]
    exits = [{"Actor": {"ID": "abc", "Attributes": {"com.docker.compose.service": "api", "exitCode": code,
                                                    "name": SECRET}}} for code in ("0", "137", "137")]
    result = stats.summarize(samples, exits)
    assert result["api", "abc"] == dict(cpu_peak=128, memory_peak=1024**3, forced_exits=2)
    assert SECRET not in str(result)
