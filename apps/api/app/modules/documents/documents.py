"""교직원 자료 목록. 기관·현재 담당 반을 먼저 거른 뒤 쪽을 나눠요."""

from app.core.pii_fields import event_query, pii_text
import hashlib
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import NoResultFound

from app.core.db import transaction
from app.core.schedule import KST


def store_public(connection, org_id, doc_type, title, source_url, fetched_at, location, text_body,
                 effective_to=None):
    """공공 자료 한 건을 documents와 조각 1개로 저장하고 chunk_id를 돌려준다. 같은 내용이면 같은 조각이다."""
    if doc_type not in ("law", "public_data") or not text_body.strip():
        raise ValueError("공공 자료 종류 또는 원문을 확인해 주세요")
    digest = hashlib.sha256((title + text_body).encode("utf-8")).hexdigest()
    params = {"org": org_id, "type": doc_type, "title": title, "url": source_url, "at": fetched_at,
              "today": datetime.now(KST).date(), "to": effective_to, "sha": digest}
    connection.execute(pii_text("""
        INSERT INTO documents (org_id,title,doc_type,visibility,source,source_url,api_called_at,effective_from,
                               effective_to,status,ingest_status,content_sha256,is_virtual)
        VALUES (:org,:title,:type,'all','public_api',:url,CAST(:at AS timestamptz),:today,:to,'active','succeeded',
                :sha,false)
        ON CONFLICT (org_id, content_sha256) DO NOTHING
    """, writes={'title': 'documents.title', 'url': 'documents.source_url'}), params)
    document = connection.execute(pii_text("""
        SELECT id,title FROM documents WHERE org_id=:org AND content_sha256=:sha AND source='public_api'
          AND doc_type=:type AND status='active' AND ingest_status='succeeded'
          AND (effective_to IS NULL OR effective_to>=:today)
    """, reads=("documents.title",)), params).mappings().one()
    if document["title"] != title:
        raise NoResultFound("저장한 자료 제목이 달라요")
    document = document["id"]
    connection.execute(pii_text("""
        INSERT INTO document_chunks (document_id,org_id,chunk_index,location,content)
        VALUES (:doc,:org,0,:location,:content) ON CONFLICT (document_id, chunk_index) DO NOTHING
    """, writes={'location': 'document_chunks.location', 'content': 'document_chunks.content'}), {"doc": document, "org": org_id, "location": location, "content": text_body})
    chunk = connection.execute(pii_text("""
        SELECT id,content FROM document_chunks WHERE document_id=:doc AND chunk_index=0
    """, reads=('document_chunks.content',)), {"doc": document}).one()
    if chunk.content != text_body:
        raise NoResultFound("저장한 자료 본문이 달라요")
    return chunk.id



def discard_failed(user, document_id):
    with transaction() as connection:
        connection.execute(text("DELETE FROM documents WHERE id=:id AND org_id=:org AND ingest_status='failed'"),
                           {"id": document_id, "org": user.org_id})


def list_documents(user, page, size, sort):
    conditions = """ FROM documents d WHERE d.org_id=:org AND (
        :director OR NOT EXISTS (
            SELECT 1 FROM document_classrooms dc WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id))
        OR EXISTS (
            SELECT 1 FROM document_classrooms dc JOIN classroom_staff cs
              ON (cs.classroom_id,cs.org_id)=(dc.classroom_id,dc.org_id)
            WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) AND cs.user_id=:user
              AND (cs.valid_from IS NULL OR cs.valid_from<=:today)
              AND (cs.valid_to IS NULL OR cs.valid_to>=:today)))"""
    values = {"org": user.org_id, "user": user.id, "director": user.role == "director",
              "today": datetime.now(KST).date(), "limit": size, "offset": (page-1)*size}
    direction = "DESC" if sort.startswith("-") else "ASC"
    with transaction() as connection:
        total = connection.scalar(text("SELECT count(*)" + conditions), values)
        if values["offset"] >= total:
            return {"items": [], "total": total, "page": page, "size": size}
        rows = connection.execute(event_query(pii_text("""
            SELECT d.*,
                ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
                      WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) ORDER BY dc.classroom_id) AS classroom_ids,
                (SELECT count(*) FROM document_chunks ch
                 WHERE (ch.document_id,ch.org_id)=(d.id,d.org_id)) AS chunk_count,
                (SELECT jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) FROM events e WHERE e.org_id=d.org_id AND e.action='tool_failed'
                 AND e.detail->>'document_id'=CAST(d.id AS text) ORDER BY e.id DESC LIMIT 1) AS job_error
        """ + conditions + f" ORDER BY d.created_at {direction}, d.id {direction} LIMIT :limit OFFSET :offset", reads=('documents.title', 'documents.source_url')), columns=('job_error',)),
                                  values).mappings().all()
    items = []
    for row in rows:
        item = {key: row[key] for key in ("id", "title", "doc_type", "visibility", "classroom_ids",
                "effective_from", "effective_to", "status", "ingest_status", "supersedes_id", "chunk_count")}
        # DDL에서 비울 수 있는 적용일은 읽기 계약의 date에 맞춰 생성일을 기본값으로 써요.
        item["effective_from"] = row["effective_from"] or row["created_at"].astimezone(KST).date()
        item["conflicts"] = []
        error = row["job_error"]
        item["error"] = ({key: error[key] for key in ("code", "message")}
                         if error and row["ingest_status"] == "failed" else None)
        items.append(item)
    return {"items": items, "total": total, "page": page, "size": size}


# 자료 올리기·상세(T20, 영민): 라우트가 backend.documents.upload·view·in_scope로 불러요
from app.modules.documents.ingest import in_scope, upload, view  # noqa: E402,F401
