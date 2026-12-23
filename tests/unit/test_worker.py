"""기본 API 실행·워커 설정과 큐 장애 경계를 확인해요. 외부 서비스는 부르지 않아요."""

import json
import os
from dataclasses import replace
from pathlib import Path
import subprocess
from uuid import uuid4

import anyio
from fastapi import BackgroundTasks
from celery.schedules import crontab
import pytest

from app import worker
from app.core import config, jobs

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("value,valid", [(None, True), ("api", True), ("worker", True), ("typo", False)])
def test_run_in_config(monkeypatch, value, valid):
    monkeypatch.delenv("RUN_IN", raising=False)
    if value is not None:
        monkeypatch.setenv("RUN_IN", value)
    if valid:
        assert config.load_settings().run_in == (value or "api")
    else:
        with pytest.raises(ValueError, match="RUN_IN"):
            config.load_settings()


def test_worker_dispatch_publishes_only_id_after_background_starts(monkeypatch):
    monkeypatch.setattr(jobs, "settings", replace(jobs.settings, run_in="worker"))
    captured = []
    monkeypatch.setattr(worker.daily_note_drafts, "apply_async", lambda **kw: captured.append(kw))
    object_id, tasks = uuid4(), BackgroundTasks()
    jobs.dispatch("daily_note", object_id, tasks)
    assert captured == []
    anyio.run(tasks)
    assert captured == [{"args": [str(object_id)], "retry": False}]


def test_publish_failure_keeps_private_error_out_of_logs(monkeypatch, caplog):
    def fail(**kwargs):
        raise ConnectionError("[TEST] private memo and secret")
    monkeypatch.setattr(worker.request_agent, "apply_async", fail)
    jobs.publish("request", uuid4())
    assert "ConnectionError" in caplog.text
    assert "private memo" not in caplog.text and "secret" not in caplog.text


def test_mock_periodic_tasks_never_open_database(monkeypatch):
    from app.core import db
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="mock", run_in="worker"))
    def fail():
        pytest.fail("mock 워커가 DB를 열면 안 돼요")
    monkeypatch.setattr(db, "get_engine", fail)
    assert worker.sweep.apply().get() == 0
    assert worker.deliver_notifications.apply().get() == 0
    assert worker.consultation_reminders.apply().get() == 0
    assert worker.expire_requests.apply().get() == 0
    assert worker.bus_auto_end.apply().get() == 0
    assert worker.orphan_media.apply().get() == 0
    worker.daily_note_drafts.apply(args=[str(uuid4())]).get()
    worker.request_agent.apply(args=[str(uuid4())]).get()


def test_beat_intervals():
    entries = worker.celery_app.conf.beat_schedule
    assert {v["task"]: v["schedule"] for v in entries.values()} == {
        "yuchion.sweep": 300.0, "yuchion.deliver_notifications": 60.0, "yuchion.consultation_reminders": 60.0,
        "yuchion.expire_requests": 60.0, "yuchion.bus_auto_end": 60.0,
        "yuchion.orphan_media": crontab(hour=5, minute=40)}  # 한국 시각. 디스크 스냅샷(04:30~05:30) 뒤
    assert worker.celery_app.conf.timezone == "Asia/Seoul"
    assert {v["task"]: v["options"]["expires"] for v in entries.values()} == {
        "yuchion.sweep": 290, "yuchion.deliver_notifications": 55, "yuchion.consultation_reminders": 55,
        "yuchion.expire_requests": 55, "yuchion.bus_auto_end": 55, "yuchion.orphan_media": 3600}
    assert jobs.API_MAINTENANCE_INTERVAL == 300


def test_media_notes_and_default_queues():
    router = worker.celery_app.amqp.Router()
    for task, queue in (("yuchion.class_photo", "media"), ("yuchion.growth_video", "video"),
                        ("yuchion.request_redraft", "default"), ("yuchion.consultation_note", "default"),
                        ("yuchion.daily_note_drafts", "notes"), ("yuchion.request_agent", "default"),
                        ("yuchion.sweep", "default"), ("yuchion.deliver_notifications", "default"),
                        ("yuchion.consultation_reminders", "default"), ("yuchion.expire_requests", "default"),
                        ("yuchion.bus_auto_end", "default"), ("yuchion.orphan_media", "default")):
        assert router.route({}, task)["queue"].name == queue


def test_one_media_worker_takes_turns_between_photos_and_videos():
    from kombu.utils.scheduling import cycle_by_name

    turns = cycle_by_name(worker.celery_app.conf.broker_transport_options["queue_order_strategy"])(["media", "video"])
    # 두 줄에 일이 남아 있는 동안 한쪽이 자리를 다 차지하지 않는다.
    assert [turns.rotate(turns.consume(2)[0]) for _ in range(6)] == ["media", "video"] * 3


def test_compose_workers_take_every_routed_queue():
    import yaml

    compose = yaml.safe_load((Path(__file__).resolve().parents[2] / "compose.yaml").read_text())
    commands = [compose["services"][name]["command"] for name in ("worker", "worker-media")]
    taken = [queue for command in commands for queue in command[command.index("-Q") + 1].split(",")]
    conf = worker.celery_app.conf
    assert sorted(taken) == sorted({conf.task_default_queue, *(r["queue"] for r in conf.task_routes.values())})


@pytest.mark.parametrize("backend,run_in,warns", [("db", "worker", False), ("db", "api", True),
                                                ("mock", "worker", True)])
def test_worker_start_warns_when_configuration_disables_tasks(monkeypatch, caplog, backend, run_in, warns):
    from celery.signals import worker_init, beat_init
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend=backend, run_in=run_in))
    for signal in (worker_init, beat_init):
        caplog.clear()
        signal.send(sender=object())
        assert ("워커 작업 비활성" in caplog.text) == warns


def test_startup_broker_check_connects_once_and_warns_without_secret(monkeypatch, caplog):
    from contextlib import contextmanager
    from types import SimpleNamespace
    calls = []
    def connect(**kwargs):
        calls.append(kwargs)
        raise ConnectionError("[TEST] private redis password")
    @contextmanager
    def connection(**kwargs):
        assert kwargs == {"connect_timeout": 2}
        yield SimpleNamespace(ensure_connection=connect)
    monkeypatch.setattr(worker.celery_app, "connection_for_write", connection)
    jobs.check_broker()
    assert calls == [{"max_retries": 0}]
    assert "워커 브로커 접속 실패" in caplog.text and "ConnectionError" in caplog.text
    assert "private redis password" not in caplog.text


def test_worker_compose_shares_api_configuration_and_initializes_database_once():
    result = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "--profile", "worker",
                             "config", "--format", "json"], cwd=ROOT, capture_output=True, text=True,
                            env={**os.environ, "DATA_BACKEND": "db", "RUN_IN": "worker"}, check=True)
    services = json.loads(result.stdout)["services"]
    assert set(services) == {"api", "db", "web", "redis", "worker", "worker-media", "beat"}
    for name in ("worker", "worker-media", "beat"):
        assert services[name]["environment"] == services["api"]["environment"]
        assert services[name]["entrypoint"] == ["celery"]
        assert services[name]["depends_on"]["api"]["condition"] == "service_healthy"
        assert services[name]["depends_on"]["redis"]["condition"] == "service_healthy"
        assert services[name]["restart"] == "unless-stopped"
        assert services[name]["image"] == services["api"]["image"] == "yuchion-api:local"
        assert "build" not in services[name]
    assert not services["redis"].get("ports")
    command = services["worker"]["command"]
    assert "--pool=threads" in command
    assert command[command.index("-Q")+1] == "default,notes"
    assert "--concurrency=" + os.getenv("WORKER_CONCURRENCY", "4") in command
    assert "inspect ping -d celery@" in services["worker"]["healthcheck"]["test"][1]
    media = services["worker-media"]
    assert media["volumes"] == services["worker"]["volumes"]
    command = media["command"]
    assert command[command.index("-Q")+1] == "media,video"
    assert media["stop_grace_period"] in ("60s", "1m0s")
    assert command[command.index("-n")+1] == "media@%h"
    assert "--pool=threads" in command
    assert "--concurrency=" + os.getenv("MEDIA_WORKER_CONCURRENCY", "1") in command
    assert "inspect ping -d media@" in media["healthcheck"]["test"][1]


def test_only_media_worker_preloads_and_failure_is_a_warning(monkeypatch, caplog):
    from unittest.mock import Mock
    from agents.photos import faces
    sender = Mock(app=worker.celery_app)
    queues = sender.app.amqp.queues
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", "[TEST] model")
    calls = []

    def load(path):
        calls.append(path)
        raise RuntimeError("[TEST] private path")

    monkeypatch.setattr(faces, "_model", load)
    monkeypatch.setattr(queues, "_consume_from", {"default": None, "notes": None})
    worker.worker_init.send(sender=sender)
    monkeypatch.setattr(queues, "_consume_from", {"media": None})
    worker.beat_init.send(sender=sender)
    assert calls == []
    worker.worker_init.send(sender=sender)
    assert calls == ["[TEST] model"]
    assert "얼굴 모델 준비 실패" in caplog.text and "private path" not in caplog.text
    monkeypatch.setenv("PHOTO_AI_BACKEND", "fixture")
    worker.worker_init.send(sender=sender)
    assert len(calls) == 1


def test_sweep_step_failure_does_not_skip_later_recovery(monkeypatch, caplog):
    # 12/10 팀 서버: 투약 글 읽기 단계가 한 번 터지자 같은 회차의 알림장 재시도·사진 재전달까지 빠졌어요
    from app.core import jobs as job_module
    from app.modules.daily_notes import runner as note_runner
    from app.modules.photos import class_photos
    from app.modules.requests import care_read, runner as request_runner
    monkeypatch.setattr(worker, "settings", replace(worker.settings, data_backend="db", run_in="worker"))
    note_id, photo_id = uuid4(), uuid4()
    monkeypatch.setattr(request_runner, "sweep_missing_cards", lambda now: 2)
    def fail():
        raise RuntimeError("[TEST] private memo")
    monkeypatch.setattr(care_read, "sweep_unread_care", fail)
    monkeypatch.setattr(note_runner, "requeue_daily_note_drafts", lambda stale_only: [note_id])
    monkeypatch.setattr(class_photos, "pending", lambda: [photo_id])
    from app.core import consultation_notes
    from app.modules.memories import memories
    expired = []
    monkeypatch.setattr(class_photos, "expire_failed", lambda: expired.append("photo"))
    monkeypatch.setattr(consultation_notes, "expire_unconfirmed", lambda: expired.append("consultation"))
    monkeypatch.setattr(memories, "expire_care_candidates", lambda: expired.append("care"))
    published = []
    monkeypatch.setattr(job_module, "publish", lambda kind, object_id: published.append((kind, object_id)))
    assert worker.sweep.apply().get() == 2
    assert published == [("daily_note", note_id), ("class_photo", photo_id)]
    assert expired == ["photo", "consultation", "care"]
    assert "unread_care" in caplog.text and "RuntimeError" in caplog.text and "private memo" not in caplog.text


@pytest.mark.parametrize("queue,expected", [("default", [["준비"]]), ("media", [])])
def test_only_the_inquiry_worker_reads_the_search_model_early(monkeypatch, queue, expected):
    from types import SimpleNamespace
    from app.modules.documents import embedding
    seen, threads = [], []
    monkeypatch.setattr(worker, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", seen.append)
    monkeypatch.setattr(worker, "Thread", lambda target, args, **kw: SimpleNamespace(start=lambda: (threads.append(kw), target(*args))))
    monkeypatch.setattr(worker.celery_app.amqp.queues, "_consume_from", {queue: None})
    worker.warm_search_model(SimpleNamespace(app=worker.celery_app))
    assert seen == expected and all(kw["daemon"] for kw in threads)
