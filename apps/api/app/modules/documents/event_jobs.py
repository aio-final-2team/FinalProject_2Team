"""스케줄 담당의 일정 읽기. 자료 한 판에 한 번 옮기고, 끝나면 다른 자료와 맞춰 보기를 이어서 돌린다."""

import logging
from uuid import UUID

from sqlalchemy import text

from app.core import page_images
from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.modules.documents import calendar, compare_jobs, compare_review, event_extract, menu_jobs
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import RoleResult, WorkItem
from app.modules.requests.events import record

log = logging.getLogger(__name__)
JOB = "event_read"


def pending(org, doc):
    with transaction() as conn:
        return conn.scalar(text("""
            SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind=:kind AND source_id=:doc AND status='open'
        """), dict(org=org, kind=JOB, doc=str(doc)))


def materials(conn, org, doc):
    data = menu_jobs.materials(conn, org, doc)
    if data is None:
        return None
    rooms = conn.scalars(text("SELECT classroom_id FROM document_classrooms WHERE org_id=:org AND document_id=:doc"),
                         dict(org=org, doc=doc)).all()
    end = conn.scalar(text("SELECT effective_to FROM documents WHERE org_id=:org AND id=:doc"), dict(org=org, doc=doc))
    return {key: data[key] for key in ("title", "start", "chunks", "names")} | {"rooms": rooms, "end": end}


def save(conn, org, doc, rows, dispatch=None):
    """다시 읽으면 확인 전 줄만 새로 적는다. 사람이 확인한 일정은 그대로다."""
    calendar.lock(conn, org)
    current = conn.scalar(text("""
        SELECT id FROM documents WHERE org_id=:org AND id=:doc AND status='active' AND ingest_status='succeeded' FOR UPDATE
    """), dict(org=org, doc=doc))
    if not current:
        return
    conn.execute(text("DELETE FROM org_events WHERE org_id=:org AND document_id=:doc AND status IN ('pending','unread')"),
                 dict(org=org, doc=doc))
    calendar.insert(conn, org, doc, rows)
    for check in compare_review.settled(conn, org, doc):
        calendar.settle(conn, org, check)
    calendar.sync_reminders(conn, org)
    if dispatch:
        _notify(conn, org, doc, rows, dispatch)


def _notify(conn, org, doc, rows, dispatch):
    """반 자료의 확인할 날짜는 담임에게 자료마다 한 번 알린다. 원 전체 자료는 원장 현황에 남는다."""
    from app.modules.notifications.notifications import enqueue as notify
    from app.modules.requests.commands import homeroom_teacher

    if not any(row["status"] == "unread" and (row["end_date"] or row["date"]) >= compare_jobs.today() for row in rows):
        return
    title = conn.scalar(text("SELECT coalesce(display_title,title) FROM documents WHERE id=:doc"), dict(doc=doc))
    for room in conn.scalars(text("SELECT classroom_id FROM document_classrooms WHERE org_id=:org AND document_id=:doc ORDER BY 1"),
                             dict(org=org, doc=doc)).all():
        if teacher := homeroom_teacher(conn, dict(org_id=org, classroom_id=room)):
            notice = record(conn, dict(org_id=org, id=None), "checked", dispatch_id=str(dispatch))
            notify(conn, notice, None, teacher, "needs_info", f"‘{title}’에 날짜를 확인할 일정이 있어요. 자료에서 봐 주세요.",
                   dedupe_key=f"{JOB}:{doc}:{teacher}")


def run(row, claim, *, handoff=False):
    from app.modules.documents.answer import graph_enabled
    from app.modules.orchestration.entry import run_dispatch

    org, doc = row["org_id"], UUID(row["source_id"])
    failed = handoff or not graph_enabled()
    data, rows, stats = None, [], {}
    if not failed:
        with transaction() as conn:
            data = materials(conn, org, doc)
    try:
        if data:  # DB를 놓고 AI를 기다린다
            with ai_run("document_events", "reader", org_id=org, target_type="document", target_id=doc):
                data["images"] = page_images.load(doc)
                rows = event_extract.extract(data.pop("title"), data.pop("start"), data.pop("chunks"), **data, stats=stats)
    except Exception as error:  # 업로드와 분리한다. 자료·오류 본문은 기록하지 않는다.
        log.warning("일정 읽기 실패 document_id=%s error_type=%s", doc, type(error).__name__)
        failed = True
    with transaction() as conn:
        if data and not failed:
            save(conn, org, doc, rows, row["id"])
        # 같은 트랜잭션에서 선점 번호·기한을 다시 검사한다. 늦은 작업의 장부도 함께 되돌아간다.
        finish = store.fail if failed else store.complete
        finish(conn, org, claim, RoleResult(WorkItem(1, JOB), audit=dict(tool_mode="model", steps_used=len(stats.get("seconds", ())))))
    if job := compare_jobs.pending(org, doc):
        run_dispatch(job)
