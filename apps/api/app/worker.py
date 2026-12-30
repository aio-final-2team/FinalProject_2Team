"""같은 DB 입구를 쓰는 Celery 태스크예요. 큐에는 입력 본문 없이 ID만 넘겨요."""

from datetime import datetime
import logging
import os
from threading import Thread

from celery import Celery
from celery.schedules import crontab
from celery.signals import before_task_publish, task_prerun, worker_init, beat_init

from app.core import jobs
from app.core.config import settings
from app.core.schedule import KST

celery_app = Celery("yuchion", broker=settings.celery_broker_url)
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json",
    task_ignore_result=True, task_default_queue="default",
    task_routes={
        "yuchion.daily_note_drafts": {"queue": "notes"},
        "yuchion.class_photo": {"queue": "media"},
        # 영상 하나가 앞에 쌓인 사진을 다 기다리지 않게 줄을 나눠요. 기본 서버의 worker-media는 두 줄을 번갈아 꺼내고, GPU 서버는 사진만 꺼내요.
        "yuchion.growth_video": {"queue": "video"},
    },
    worker_prefetch_multiplier=1, task_acks_late=True, task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 2, "queue_order_strategy": "round_robin"},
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
        # 매일 디스크 스냅샷(04:30~05:30에 시작)을 찍은 뒤에 지워요. 잘못 지워도 그날 스냅샷에 남아 있어요.
        "orphan-media": {"task": "yuchion.orphan_media", "schedule": crontab(hour=5, minute=40),
                         "options": {"expires": 3600}},
    },
)


@before_task_publish.connect
def stamp(sender, headers, **kwargs):
    if sender and sender.startswith("yuchion.") and sender != daily_note_drafts.name:
        headers["published_at"] = jobs.time()


@task_prerun.connect
def measure_queue(task, **kwargs):
    req = task.request
    sent = (req.headers or {}).get("published_at")
    if task.name.startswith("yuchion.") and isinstance(sent, (int, float)):
        info = req.delivery_info or {}
        jobs.queue_wait(info.get("routing_key"), task.name.split(".")[-1], sent,
                        req.retries + 1, bool(info.get("redelivered")))


def enabled():
    return settings.data_backend == "db" and settings.run_in == "worker"


@worker_init.connect
@beat_init.connect
def warn_disabled_worker(**kwargs):
    if not enabled():
        logging.getLogger(__name__).warning(
            "워커 작업 비활성: DATA_BACKEND=db·RUN_IN=worker와 worker 프로필을 함께 설정해 주세요.")


@worker_init.connect
def warm_media_worker(sender, **kwargs):
    if not enabled() or os.getenv("PHOTO_AI_BACKEND") != "insightface":
        return
    if getattr(sender, "app", None) is not celery_app or "media" not in sender.app.amqp.queues.consume_from:
        return
    try:
        from agents.photos import faces
        faces._model(os.getenv("PHOTO_MODEL_DIR", "/opt/insightface"))
    except Exception as error:
        logging.getLogger(__name__).warning("얼굴 모델 준비 실패, 첫 사진에서 다시 시도해요. error_type=%s",
                                            type(error).__name__)
        if os.getenv("PHOTO_INFER_DEVICE") == "cuda":
            # GPU를 못 쓰는 일꾼이 사진을 가져가 실패만 남기지 않게 받기 전에 끝내요. 사진은 기본 서버가 계속 정리해요.
            raise SystemExit(1) from error


@worker_init.connect
def warm_search_model(sender, **kwargs):
    """문의 일꾼이 새로 뜨면 자료 검색 모델을 미리 읽어, 배포한 뒤 첫 문의가 모델 읽기를 기다리지 않게 해요. 일은 읽는 동안에도 받아요."""
    if not enabled() or getattr(sender, "app", None) is not celery_app or "default" not in sender.app.amqp.queues.consume_from:
        return
    from app.modules.documents import embedding
    Thread(target=embedding.embed, args=(["준비"],), name="warm-search-model", daemon=True).start()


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
        from app.modules.documents import menu_questions
        from app.modules.documents.embedding import sweep_missing
        from app.modules.memories.memories import expire_care_candidates
        from app.modules.photos.class_photos import expire_failed, pending
        from app.modules.requests.care_read import sweep_unread_care
        from app.modules.requests.runner import sweep_missing_cards
        count = isolated_step("missing_cards", lambda: sweep_missing_cards(datetime.now(KST)))
        isolated_step("unread_care", sweep_unread_care)
        from app.modules.requests import pickup_notice
        isolated_step("pickup_notice", pickup_notice.sweep)
        isolated_step("document_vectors", sweep_missing)
        isolated_step("menu_questions", menu_questions.sweep)
        for input_id in isolated_step("daily_note_drafts", lambda: requeue_daily_note_drafts(stale_only=True)) or []:
            publish("daily_note", input_id)
        isolated_step("expired_class_photos", expire_failed)
        for photo_id in isolated_step("class_photos", pending) or []:
            publish("class_photo", photo_id)
        isolated_step("consultation_drafts", expire_unconfirmed)
        isolated_step("withdrawn_children", purge_due)
        isolated_step("expired_logs", purge_expired)
        isolated_step("quality_scoring", online_judge.sweep)
        isolated_step("care_candidates", expire_care_candidates)
        return count or 0
    return 0


@celery_app.task(name="yuchion.orphan_media")
def orphan_media():
    """내린 반 사진처럼 DB의 어떤 행도 가리키지 않는 파일을 지워요. 생긴 지 하루가 안 된 파일은 남겨요."""
    if enabled():
        from app.core.jobs import isolated_step
        from app.maintenance import media_sweep
        found = isolated_step("orphan_media", media_sweep.sweep_daily)
        if found is not None:
            logging.getLogger(__name__).info("남은 파일 정리 count=%s", len(found))
            return len(found)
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
    """시간표대로 출발 → 모의 운행 자리 넣기 → 10분 넘게 위치가 없는 운행 끝내기 순서예요. 돌려준 값은 끝낸 운행 수예요."""
    if enabled():
        from app.core.jobs import isolated_step
        from app.modules.bus.bus import auto_end, simulate, start_due
        isolated_step("bus_schedules", start_due)
        isolated_step("bus_simulation", simulate)
        return auto_end()
    return 0
