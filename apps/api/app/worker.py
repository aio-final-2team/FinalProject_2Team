"""같은 DB 입구를 쓰는 Celery 태스크예요. 큐에는 입력 본문 없이 ID만 넘겨요."""

from datetime import datetime
from contextvars import ContextVar
from uuid import uuid4
import logging
import os
from time import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from celery import Celery
from celery.signals import before_task_publish, worker_init, beat_init, after_setup_logger, after_setup_task_logger, task_prerun, task_postrun

from app.core.log_redact import install_log_redaction, server_trace_id

_task_traces = ContextVar("task_log_tokens", default=())

if os.getenv("PROCESS_ROLE") == "beat":
    # 스케줄러는 인증·암호화·DB 자격 없이 작업명만 발행한다.
    settings = SimpleNamespace(data_backend=os.getenv("DATA_BACKEND", "mock"),
        run_in=os.getenv("RUN_IN", "worker"),
        celery_broker_url=os.getenv("CELERY_BROKER_URL", "redis://redis:6379/0"))
    KST = ZoneInfo("Asia/Seoul")
else:
    from app.core import jobs
    from app.core.config import settings
    from app.core.schedule import KST

celery_app = Celery("yuchion", broker=settings.celery_broker_url)
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json",
    task_ignore_result=True, task_default_queue="default",
    task_routes={"yuchion.daily_note_drafts": {"queue": "notes"}},
    worker_prefetch_multiplier=1, task_acks_late=True, task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2},
    timezone="Asia/Seoul", enable_utc=True,
    beat_schedule={
        "missing-cards-and-drafts": {"task": "yuchion.sweep", "schedule": 300.0,
                                     "options": {"expires": 290}},
        "notifications": {"task": "yuchion.deliver_notifications", "schedule": 60.0,
                          "options": {"expires": 55}},
        "consultation-reminders": {"task": "yuchion.consultation_reminders", "schedule": 60.0,
                                   "options": {"expires": 55}},
        "request-expiry": {"task": "yuchion.expire_requests", "schedule": 60.0,
                           "options": {"expires": 55}},
        "bus-auto-end": {"task": "yuchion.bus_auto_end", "schedule": 60.0,
                         "options": {"expires": 55}},
    },
)


@before_task_publish.connect
def stamp(sender, headers, **kwargs):
    if sender and sender.startswith("yuchion.") and sender != daily_note_drafts.name:
        headers["published_at"] = time() if os.getenv("PROCESS_ROLE") == "beat" else jobs.time()


@task_prerun.connect
def measure_queue(task, **kwargs):
    req = task.request
    sent = (req.headers or {}).get("published_at")
    if task.name.startswith("yuchion.") and isinstance(sent, (int, float)):
        info = req.delivery_info or {}
        jobs.queue_wait(info.get("routing_key"), task.name.split(".")[-1], sent,
                        req.retries + 1, bool(info.get("redelivered")))


@after_setup_logger.connect
@after_setup_task_logger.connect
def protect_worker_logs(**kwargs):
    install_log_redaction()


@task_prerun.connect
def start_task_trace(**kwargs):
    _task_traces.set((*_task_traces.get(), server_trace_id.set(uuid4())))


@task_postrun.connect
def end_task_trace(**kwargs):
    tokens = _task_traces.get()
    if tokens:
        server_trace_id.reset(tokens[-1])
        _task_traces.set(tokens[:-1])


def enabled():
    return os.getenv("PROCESS_ROLE") != "beat" and settings.data_backend == "db" and settings.run_in == "worker"


@worker_init.connect
def discard_bootstrap_credentials(**kwargs):
    # 팀 공용 환경 앵커는 유지하고 장기 워커가 시작할 때 기동 전용 자격을 버린다.
    for name in ("DB_MIGRATION_URL", "DB_BOOTSTRAP_URL", "DB_APP_PASSWORD", "DB_BUS_PASSWORD",
                 "DB_MIGRATION_PASSWORD", "DB_BACKUP_PASSWORD", "DB_SUPPORT_PASSWORD",
                 "DB_BACKUP_URL", "DB_SUPPORT_URL"):
        os.environ.pop(name, None)


@worker_init.connect
@beat_init.connect
def warn_disabled_worker(**kwargs):
    if os.getenv("PROCESS_ROLE") != "beat" and not enabled():
        logging.getLogger(__name__).warning(
            "워커 작업 비활성: DATA_BACKEND=db·RUN_IN=worker와 worker 프로필을 함께 설정해 주세요.")


@celery_app.task(name="yuchion.daily_note_drafts")
def daily_note_drafts(input_id):
    if enabled():
        from app.modules.daily_notes.runner import run_daily_note_drafts
        run_daily_note_drafts(input_id)


@celery_app.task(name="yuchion.request_agent")
def request_agent(request_id):
    if enabled():
        from app.modules.requests.runner import run_request
        run_request(request_id)


@celery_app.task(name="yuchion.agent_dispatch")
def agent_dispatch(dispatch_id):
    if enabled():
        from app.modules.orchestration.entry import run_dispatch
        run_dispatch(dispatch_id)


@celery_app.task(name="yuchion.consultation_note")
def consultation_note(note_id):
    if enabled():
        from app.core.jobs import run_consultation_note
        run_consultation_note(note_id)


@celery_app.task(name="yuchion.request_redraft")
def request_redraft(request_id):
    """학부모가 답을 받은 뒤 글을 더 남기면 새 글까지 넣은 대화로 초안을 다시 써요(실패하면 빈 초안 그대로)."""
    if enabled():
        from app.modules.requests.redraft import redraft_request
        redraft_request(request_id)


@celery_app.task(name="yuchion.class_photo")
def class_photo(photo_id):
    if enabled():
        from app.modules.photos.class_photos import run
        run(photo_id)


@celery_app.task(name="yuchion.growth_video")
def growth_video(video_id):
    if enabled():
        from app.core.growth_videos import run
        run(video_id)


@celery_app.task(name="yuchion.sweep")
def sweep():
    if enabled():
        from app.core.consultation_notes import expire_unconfirmed
        from app.core import online_judge
        from app.core.log_policy import purge_expired
        from app.maintenance.purge_withdrawn import purge_due
        from app.core.jobs import isolated_step, publish
        from app.modules.daily_notes.runner import requeue_daily_note_drafts
        from app.modules.memories.memories import expire_care_candidates
        from app.modules.photos.class_photos import pending
        from app.modules.requests.care_read import sweep_unread_care
        from app.modules.requests.runner import sweep_missing_cards
        count = isolated_step("missing_cards", lambda: sweep_missing_cards(datetime.now(KST)))
        isolated_step("unread_care", sweep_unread_care)
        for input_id in isolated_step("daily_note_drafts", lambda: requeue_daily_note_drafts(stale_only=True)) or []:
            publish("daily_note", input_id)
        for photo_id in isolated_step("class_photos", pending) or []:
            publish("class_photo", photo_id)
        isolated_step("consultation_drafts", expire_unconfirmed)
        isolated_step("withdrawn_children", purge_due)
        isolated_step("expired_logs", purge_expired)
        isolated_step("quality_scoring", online_judge.sweep)
        isolated_step("care_candidates", expire_care_candidates)
        return count or 0
    return 0


@celery_app.task(name="yuchion.deliver_notifications")
def deliver_notifications():
    if enabled():
        from app.modules.notifications.delivery import deliver_pending
        return deliver_pending()
    return 0


@celery_app.task(name="yuchion.consultation_reminders")
def consultation_reminders():
    if enabled():
        from app.modules.consultations.reminders import sweep_consultation_notifications
        return sweep_consultation_notifications()
    return 0


@celery_app.task(name="yuchion.expire_requests")
def expire_requests():
    if enabled():
        from app.modules.requests.requests import sweep_expired_requests
        return sweep_expired_requests()
    return 0


@celery_app.task(name="yuchion.bus_auto_end")
def bus_auto_end():
    if enabled():
        from app.modules.bus.bus import auto_end
        return auto_end()
    return 0
