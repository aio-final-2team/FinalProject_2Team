"""커밋한 작업 ID만 API 백그라운드 또는 Celery로 넘겨요."""

import logging
from time import time

from app.core.config import settings

log = logging.getLogger(__name__)
API_MAINTENANCE_INTERVAL = 300


def isolated_step(name, run):
    """주기 점검 한 단계. 실패해도 다음 단계(알림장 재시도·사진 정리)는 돌아요. 오류 내용은 남기지 않고 종류만 남겨요."""
    try:
        return run()
    except Exception as error:
        log.error("주기 점검 단계 실패 step=%s error_type=%s", name, type(error).__name__)
        return None


def run_api_maintenance():
    """API 단독 실행의 점검. 여러 API 프로세스가 동시에 AI 재전달을 하지 않아요."""
    from datetime import datetime
    from sqlalchemy import text
    from app.core.db import transaction
    from app.core.schedule import KST
    from app.modules.requests.requests import sweep_expired_requests
    from app.modules.requests.runner import sweep_missing_cards

    try:
        with transaction() as connection:
            if not connection.scalar(text(
                "SELECT pg_try_advisory_xact_lock(hashtextextended('api:maintenance',0))"
            )):
                return
            # 이 연결은 잠금만 쥐어요. 단계마다 자기 트랜잭션을 따로 열어서, 한 단계 실패가 다른 단계에 번지지 않아요.
            from app.core.consultation_notes import expire_unconfirmed
            from app.core import online_judge
            from app.core.log_policy import purge_expired
            from app.maintenance.purge_withdrawn import purge_due
            from app.modules.photos.class_photos import pending, run
            from app.modules.documents import menu_questions
            from app.modules.documents.embedding import sweep_missing
            from app.modules.requests.care_read import sweep_unread_care
            isolated_step("expired_requests", sweep_expired_requests)
            isolated_step("missing_cards", lambda: sweep_missing_cards(datetime.now(KST)))
            isolated_step("unread_care", sweep_unread_care)
            isolated_step("document_vectors", sweep_missing)
            isolated_step("menu_questions", menu_questions.sweep)
            for photo_id in isolated_step("class_photos", pending) or []:
                run(photo_id)
            isolated_step("consultation_drafts", expire_unconfirmed)
            isolated_step("withdrawn_children", purge_due)
            isolated_step("expired_logs", purge_expired)
            isolated_step("quality_scoring", online_judge.sweep)
            from app.modules.memories.records import maintenance
            maintenance()
    except Exception as error:
        log.error("API 주기 점검 실패 error_type=%s", type(error).__name__)
    # 점검 잠금의 연결까지 놓은 뒤 읽어요. 다른 점검의 실패도 이 재시도를 막지 않아요.
    run_pickup_maintenance()


def run_pickup_maintenance(*, mode="db"):
    from app.modules.requests import pickup_notice
    return isolated_step("pickup_notice", lambda: pickup_notice.sweep(mode=mode))


def check_broker():
    """시작 때 한 번만 확인해요. 접속 실패는 경고하고 API는 계속 띄워요."""
    from app.worker import celery_app
    try:
        with celery_app.connection_for_write(connect_timeout=2) as connection:
            connection.ensure_connection(max_retries=0)
    except Exception as error:
        log.warning("워커 브로커 접속 실패: worker 프로필·CELERY_BROKER_URL을 확인해 주세요. error_type=%s",
                    type(error).__name__)


def publish(job, object_id):
    from app.worker import agent_dispatch, daily_note_drafts, request_agent, request_redraft, class_photo, growth_video, consultation_note
    task = {"agent_dispatch": agent_dispatch, "daily_note": daily_note_drafts, "request": request_agent, "redraft": request_redraft,
            "class_photo": class_photo, "growth_video": growth_video, "consultation_note": consultation_note}[job]
    try:
        task.apply_async(args=[str(object_id)], retry=False)
    except Exception as error:
        # 접수한 행은 유지해요. 요청은 주기 점검으로, 알림장은 실패 표시 뒤 담임의 다시 만들기로 복구해요.
        log.error("작업 전달 실패 job=%s id=%s error_type=%s", job, object_id, type(error).__name__)
        if job == "daily_note":
            from app.modules.daily_notes.runner import queue_failed
            queue_failed(object_id)
        elif job == "growth_video":
            from app.core.growth_videos import queue_failed
            queue_failed(object_id)
        elif job == "consultation_note":
            from app.core.consultation_notes import queue_failed
            queue_failed(object_id)


def queue_wait(queue, job, sent, attempt=1, redelivered=False):
    wait = max(0, round(1000 * (time() - sent)))
    log.info("queue=%s job_kind=%s queue_wait_ms=%d attempt=%d redelivered=%s",
             queue, job, wait, attempt, redelivered)


def dispatch(job, object_id, background_tasks):
    if settings.run_in == "worker" and not (job == "growth_video" and settings.data_backend == "mock"):
        background_tasks.add_task(publish, job, object_id)
    else:
        from app.modules.orchestration.entry import run_dispatch
        from app.modules.daily_notes.runner import run_daily_note_drafts
        from app.modules.requests.redraft import redraft_request
        from app.modules.requests.runner import run_request
        from app.modules.photos.class_photos import run as run_class_photo
        from app.core.growth_videos import run as run_growth_video
        run = {"agent_dispatch": run_dispatch, "daily_note": run_daily_note_drafts, "request": run_request, "redraft": redraft_request,
               "class_photo": run_class_photo, "growth_video": run_growth_video,
               "consultation_note": run_consultation_note}[job]
        sent = time()

        def start(key):
            if job != "daily_note":  # 알림장 대기는 작성 이력에서 센다.
                queue_wait("api", job, sent)
            run(key)

        background_tasks.add_task(start, object_id)


def run_consultation_note(note_id):
    from app.core.consultation_notes import run
    from app.modules.consultations.notes import continuing
    from app.modules.orchestration import entry

    # 이어 녹음한 뒷부분은 A로 끝난 기록에도 여기서 붙여요.
    if settings.data_backend == "mock" or continuing(note_id) or not entry.run_source("consult_summary", note_id):
        run(note_id)


def dispatch_if_a(request_id, background_tasks):
    from app.core.db import transaction
    from app.modules.orchestration import store

    with transaction() as conn:
        design = store.started_design(conn, "request", request_id)
    if design == "a":
        dispatch("request", request_id, background_tasks)


def dispatch_prep(booking_id, background_tasks):
    """상담을 확정하면 준비를 바로 시작해요. 주기 점검을 기다리면 확정한 담임이 상담을 열어도 몇 분 동안 준비가 안 보여요."""
    from app.core.db import transaction
    from app.modules.orchestration import store

    with transaction() as conn:
        key = store.waiting(conn, "consult_prep", booking_id)
    if key:
        dispatch("agent_dispatch", key, background_tasks)
