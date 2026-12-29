"""스케줄 담당의 자료 읽기. 반별 행사 점검과 달리 한 판은 한 건만 선점한다."""

import json
import logging
from uuid import UUID

from sqlalchemy import text

from app.core.ai_runs import ai_run
from app.core.db import transaction
from app.modules.documents import calendar, menu_check, menu_questions
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import RoleResult, WorkItem

log = logging.getLogger(__name__)
JOB = "menu_read"


def materials(conn, org, doc):
    row = conn.execute(text("""
        SELECT coalesce(display_title,title) AS title,coalesce(effective_from,(created_at AT TIME ZONE 'Asia/Seoul')::date) AS start
        FROM documents WHERE org_id=:org AND id=:doc AND status IN ('active','conflict_pending')
          AND ingest_status='succeeded' AND source IN ('uploaded','virtual')
    """), dict(org=org, doc=doc)).mappings().one_or_none()
    if not row:
        return None
    chunks = conn.execute(text("""
        SELECT chunk_index,content FROM document_chunks WHERE org_id=:org AND document_id=:doc ORDER BY chunk_index
    """), dict(org=org, doc=doc)).all()
    names = conn.scalars(text("SELECT DISTINCT display_name FROM children WHERE org_id=:org"), dict(org=org)).all()
    return dict(row, chunks=chunks, names=names, closed=calendar.closed_spans(conn, org))


def insert(conn, org, doc, rows):
    conn.execute(text("""
        INSERT INTO menu_book(org_id,document_id,day,meal,dishes,legend,evidence,status)
        VALUES (:org,:doc,:day,:meal,CAST(:dishes AS jsonb),CAST(:legend AS jsonb),CAST(:evidence AS jsonb),:status)
    """), [dict(org=org, doc=doc, **{k: json.dumps(v, ensure_ascii=False) if k in ("dishes", "legend", "evidence")
                                   else v for k, v in row.items()}) for row in rows])


def run(row, claim, *, handoff=False):
    from app.modules.documents.answer import graph_enabled

    org, doc = row["org_id"], UUID(row["source_id"])
    with transaction() as conn:
        data = materials(conn, org, doc)
    failed = handoff or not graph_enabled()
    try:
        with ai_run("document_menu", "reader", org_id=org, target_type="document", target_id=doc):
            result = menu_check.extract(**data) if data and not failed else []
    except Exception as error:  # 업로드와 분리한다. 자료·오류 본문은 기록하지 않는다.
        log.warning("식단 읽기 실패 document_id=%s error_type=%s", doc, type(error).__name__)
        result, failed = [], True
    with transaction() as conn:
        current = conn.scalar(text("""
            SELECT id FROM documents WHERE org_id=:org AND id=:doc AND status IN ('active','conflict_pending')
              AND ingest_status='succeeded' FOR UPDATE
        """), dict(org=org, doc=doc))
        if current:
            held = set(conn.execute(text("SELECT day,meal FROM menu_book WHERE org_id=:org AND document_id=:doc AND status='confirmed'"), dict(org=org, doc=doc)).all())
            conn.execute(text("DELETE FROM menu_book WHERE org_id=:org AND document_id=:doc AND status IN ('pending','unread','empty')"), dict(org=org, doc=doc))
            fresh = [r for r in (result or [menu_check.marker("unread", "자료를 읽지 못했어요")]) if (r["day"], r["meal"]) not in held]
            if fresh:
                insert(conn, org, doc, fresh)
        # 같은 트랜잭션에서 선점 번호·기한을 다시 검사한다. 늦은 작업의 장부도 함께 되돌아간다.
        finish = store.fail if failed else store.complete
        finish(conn, org, claim, RoleResult(WorkItem(1, JOB), audit=dict(tool_mode="model", steps_used=1)))
    try:
        menu_questions.refresh(org)
    except Exception as error:  # 못 마친 준비는 주기 점검이 이어서 한다.
        log.warning("알레르기 물음 준비 실패 document_id=%s error_type=%s", doc, type(error).__name__)


def pending(org, doc):
    with transaction() as conn:
        return conn.scalar(text("""
            SELECT id FROM agent_dispatch WHERE org_id=:org AND source_kind='menu_read' AND source_id=:doc
              AND status='open'
        """), dict(org=org, doc=str(doc)))
