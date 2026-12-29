"""교직원 자료 목록. 기관·현재 담당 반을 먼저 거른 뒤 쪽을 나눠요."""

import hashlib
from datetime import datetime

from sqlalchemy import text

from app.core import page_images
from app.core.db import transaction
from app.core.document_withdraw import WITHDRAWN
from app.core.schedule import KST
from app.modules.documents import compare_review
from app.modules.documents.public_title import public_title


def store_public(connection, org_id, doc_type, title, source_url, fetched_at, location, text_body,
                 effective_to=None):
    """공공 자료 한 건을 documents와 조각 1개로 저장하고 chunk_id를 돌려준다. 같은 내용이면 같은 조각이다."""
    if doc_type not in ("law", "public_data") or not text_body.strip():
        raise ValueError("공공 자료 종류 또는 원문을 확인해 주세요")
    digest = hashlib.sha256((title + text_body).encode("utf-8")).hexdigest()
    params = {"org": org_id, "type": doc_type, "title": title, "url": source_url, "at": fetched_at,
              "today": datetime.now(KST).date(), "to": effective_to, "sha": digest}
    connection.execute(text("""
        INSERT INTO documents (org_id,title,doc_type,visibility,source,source_url,api_called_at,effective_from,
                               effective_to,status,ingest_status,content_sha256,is_virtual)
        VALUES (:org,:title,:type,'all','public_api',:url,CAST(:at AS timestamptz),:today,:to,'active','succeeded',
                :sha,false)
        ON CONFLICT (org_id, content_sha256) DO NOTHING
    """), params)
    document = connection.execute(text("""
        SELECT id FROM documents WHERE org_id=:org AND content_sha256=:sha AND source='public_api'
          AND doc_type=:type AND title=:title AND status='active' AND ingest_status='succeeded'
          AND (effective_to IS NULL OR effective_to>=:today)
    """), params).scalar_one()
    connection.execute(text("""
        INSERT INTO document_chunks (document_id,org_id,chunk_index,location,content)
        VALUES (:doc,:org,0,:location,:content) ON CONFLICT (document_id, chunk_index) DO NOTHING
    """), {"doc": document, "org": org_id, "location": location, "content": text_body})
    return connection.execute(text("""
        SELECT id FROM document_chunks WHERE document_id=:doc AND chunk_index=0 AND content=:content
    """), {"doc": document, "content": text_body}).scalar_one()


def discard_failed(user, document_id):
    with transaction() as connection:
        deleted = connection.execute(text("DELETE FROM documents WHERE id=:id AND org_id=:org AND ingest_status='failed'"),
                           {"id": document_id, "org": user.org_id}).rowcount
    if deleted:
        page_images.remove(document_id)


PARENT_DOC_TYPES = ("notice", "menu")


def list_documents(user, page, size, sort):
    if user.role == "parent":
        return _parent_documents(user, page, size, sort)
    conditions = """ FROM documents d WHERE d.org_id=:org AND right(d.content_sha256,10)<>:withdrawn AND (
        :director OR NOT EXISTS (
            SELECT 1 FROM document_classrooms dc WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id))
        OR EXISTS (
            SELECT 1 FROM document_classrooms dc JOIN classroom_staff cs
              ON (cs.classroom_id,cs.org_id)=(dc.classroom_id,dc.org_id)
            WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) AND cs.user_id=:user
              AND (cs.valid_from IS NULL OR cs.valid_from<=:today)
              AND (cs.valid_to IS NULL OR cs.valid_to>=:today)))"""
    values = {"org": user.org_id, "user": user.id, "director": user.role == "director", "withdrawn": WITHDRAWN,
              "today": datetime.now(KST).date(), "limit": size, "offset": (page-1)*size}
    listing = _page(conditions, values, page, size, sort)
    with transaction() as connection:
        numbers = compare_review.counts(connection, user, [item["id"] for item in listing["items"]])
    return {**listing, "items": [{**item, "open_conflicts": numbers[str(item["id"])]} for item in listing["items"]]}


def _parent_documents(user, page, size, sort):
    """학부모 목록: 상세(in_scope)와 같은 범위에서 통신문·식단표만. 적재가 끝난 것만 보여요."""
    from app.core.calendar import _classes

    conditions = """ FROM documents d WHERE d.org_id=:org AND d.status='active' AND d.ingest_status='succeeded'
        AND d.visibility<>'staff' AND d.doc_type = ANY(CAST(:types AS text[])) AND (
        NOT EXISTS (SELECT 1 FROM document_classrooms dc WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id))
        OR EXISTS (SELECT 1 FROM document_classrooms dc
                   WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) AND dc.classroom_id = ANY(CAST(:classes AS uuid[]))))"""
    values = {"org": user.org_id, "types": list(PARENT_DOC_TYPES), "classes": list(_classes(user)),
              "limit": size, "offset": (page-1)*size}
    return _page(conditions, values, page, size, sort, parent=True)


def _page(conditions, values, page, size, sort, *, parent=False):
    direction = "DESC" if sort.startswith("-") else "ASC"
    with transaction() as connection:
        total = connection.scalar(text("SELECT count(*)" + conditions), values)
        if values["offset"] >= total:
            return {"items": [], "total": total, "page": page, "size": size}
        rows = connection.execute(text("""
            SELECT d.*,
                ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
                      WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) ORDER BY dc.classroom_id) AS classroom_ids,
                (SELECT count(*) FROM document_chunks ch
                 WHERE (ch.document_id,ch.org_id)=(d.id,d.org_id)) AS chunk_count,
                (SELECT e.detail FROM events e WHERE e.org_id=d.org_id AND e.action='tool_failed'
                 AND e.detail->>'document_id'=CAST(d.id AS text) ORDER BY e.id DESC LIMIT 1) AS job_error
        """ + conditions + f" ORDER BY d.created_at {direction}, d.id {direction} LIMIT :limit OFFSET :offset"),
                                  values).mappings().all()
    items = []
    for row in rows:
        item = {key: row[key] for key in ("id", "title", "display_title", "doc_type", "visibility", "classroom_ids",
                "effective_from", "effective_to", "status", "ingest_status", "supersedes_id", "chunk_count")}
        # DDL에서 비울 수 있는 적용일은 읽기 계약의 date에 맞춰 생성일을 기본값으로 써요.
        item["effective_from"] = row["effective_from"] or row["created_at"].astimezone(KST).date()
        if parent:  # 상세(view)와 같이 파일 이름을 보이지 않아요
            item["title"] = public_title(row["doc_type"], item["effective_from"])
        item["conflicts"] = []
        item["open_conflicts"] = 0
        error = row["job_error"]
        item["error"] = ({key: error[key] for key in ("code", "message")}
                         if error and row["ingest_status"] == "failed" else None)
        items.append(item)
    return {"items": items, "total": total, "page": page, "size": size}


# 자료 올리기·상세(T20, 영민): 라우트가 backend.documents.upload·view·in_scope로 불러요
from app.modules.documents.ingest import in_scope, rename, upload, view  # noqa: E402,F401
# 식단 장부: 자료 응답의 확인 상태·읽기 작업, 날짜별 식단, 원문 대조 확인
from app.modules.documents.menu_book import listing as meals  # noqa: E402,F401
from app.modules.documents.menu_jobs import pending as menu_job  # noqa: E402,F401
from app.modules.documents.menu_questions import refresh as prepare_questions, save as answer_menu  # noqa: E402,F401
from app.modules.documents.menu_review import confirm as confirm_menu, view as menu_review  # noqa: E402,F401
# 원 일정: 올린 뒤 돌릴 일정 읽기, 자료 응답의 옮긴 일정
from app.modules.documents.event_jobs import pending as event_job  # noqa: E402,F401
from app.modules.documents.event_review import view as event_review  # noqa: E402,F401
# 자료 맞춰 보기: 올린 뒤 돌릴 작업, 자료 응답의 엇갈린 곳, 맞는 쪽 고르기, 실패한 것 다시 하기
from app.modules.documents.compare_jobs import pending as compare_job  # noqa: E402,F401
from app.modules.documents.compare_review import choose as choose_conflict, retry as compare_again, view as comparison  # noqa: E402,F401

from app.modules.documents.withdraw import info as withdraw_info, withdraw  # noqa: E402,F401
