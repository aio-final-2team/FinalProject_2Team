"""자료 올리기(DB): 접수 → 뒤에서 조각 나누기 → 저장 (T20, FR-04·FR-13·NFR-07).

API 3.x `POST /documents`(202)·`GET /documents/{id}`, DB `documents`·`document_chunks`·`document_classrooms`.
- 조각 나누기는 모델을 부르지 않는 가벼운 일이라 접수 요청 안에서 바로 끝낸다(모의 API와 같음).
  파일 원문 열이 DB에 없어서 뒤 작업(API·Celery 워커)으로 넘기지 않는다. 202 응답의 `ingest_status`는
  `succeeded`·`failed`다. 성공한 자료는 `GET /documents/{id}`로 보고, 새로 올린 자료가 실패하면 행을 남기지 않아
  그 ID의 GET은 404다(실패 이유는 202 응답의 `error`와 이력 `tool_failed`). 무거운 임베딩(T33)은 저장된 조각을 읽어 뒤에서 한다.
- 조각은 `## ` 제목 단위(`parsing.split_chunks`), 제목이 근거 위치(`location`).
- 올린 자료와 '바꾸기'는 바로 쓴다. 다른 자료와 다르게 적힌 곳은 스케줄 담당이 뒤에서 찾아 그 줄만 사람에게 묻는다
  (`compare_jobs`·`compare_review`). `conflict_pending`은 그 전에 세워 둔 자료에만 남아 있다.
- 임베딩(`embedding`)은 비워 둔다. 검색은 낱말 검색(`search.py`)이고, bge-m3는 T33에서 붙인다(11/23 결정).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

from sqlalchemy import text

from app.core import config, scope
from app.core.calendar import affects_calendar
from app.core.db import transaction
from app.core.document_text import extract_text
from app.core.errors import ApiError
from app.core.schedule import KST
from agents.guardrails.injection import suspicious_chunk

from . import conflicts, embedding
from .calendar import carry_events, sync_reminders
from .public_title import new_display_title, public_title
from .parsing import Chunk, DocumentFormatError, DocumentMeta, ParsedDocument, parse_document, split_chunks

log = logging.getLogger(__name__)
FIELDS = ("id", "title", "display_title", "doc_type", "visibility", "classroom_ids", "effective_from", "effective_to",
          "status", "ingest_status", "supersedes_id", "chunk_count")

_ROW = """
    SELECT d.*,
        ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
              WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id) ORDER BY dc.classroom_id) AS classroom_ids,
        (SELECT count(*) FROM document_chunks ch WHERE (ch.document_id,ch.org_id)=(d.id,d.org_id)) AS chunk_count,
        (SELECT e.detail FROM events e WHERE e.org_id=d.org_id AND e.action='tool_failed'
           AND e.detail->>'document_id'=CAST(d.id AS text) ORDER BY e.id DESC LIMIT 1) AS job_error,
        (SELECT e.detail FROM events e WHERE e.org_id=d.org_id AND e.action='checked'
           AND e.detail->>'document_id'=CAST(d.id AS text) ORDER BY e.id DESC LIMIT 1) AS job_check
    FROM documents d WHERE d.id=:id AND d.org_id=:org
"""


def _today():
    return datetime.now(KST).date()


def _row(connection, org_id, document_id):
    return connection.execute(text(_ROW), {"id": document_id, "org": org_id}).mappings().one_or_none()


def in_scope(user, document_id):
    """자료 상세 범위: 원장은 같은 기관 전체, 담임은 원 전체 자료와 지금 담당 반 자료(API 3.x ⑤).
    학부모는 원 일정 출처를 열 때만 와요: 사용 중인 보호자용 자료 중 원 전체·아이 반 자료만 봐요."""
    from app.core.calendar import _classes, _sees

    with transaction() as connection:
        row = _row(connection, user.org_id, document_id)
        allowed = row is not None and (
            (row["status"] == "active" and _sees(user, row, _classes(user))) if user.role == "parent" else
            user.role == "director" or not row["classroom_ids"]
            or any(scope._classroom(connection, user, c) for c in row["classroom_ids"]))
    return scope._checked(user, row, allowed, "document", document_id)


def view(row, *, include_chunks=False, parent=False) -> dict:
    item = {key: row[key] for key in FIELDS}
    item["effective_from"] = row["effective_from"] or row["created_at"].astimezone(KST).date()
    if parent:
        item["title"] = public_title(row["doc_type"], item["effective_from"])
    item["classroom_ids"] = list(row["classroom_ids"] or [])
    item["conflicts"] = (row["job_check"] or {}).get("conflicts", []) if row["status"] == "conflict_pending" else []
    error = row["job_error"]
    item["error"] = ({key: error[key] for key in ("code", "message")}
                     if error and row["ingest_status"] == "failed" else None)
    if include_chunks:
        with transaction() as connection:
            chunks = connection.execute(text("""
                SELECT chunk_index AS index,location,content FROM document_chunks
                WHERE document_id=:id AND org_id=:org ORDER BY chunk_index
            """), {"id": row["id"], "org": row["org_id"]}).mappings().all()
        item["chunks"] = [{**chunk, "suspicious": suspicious_chunk(chunk["content"])} for chunk in chunks]
    return item


def upload(user, filename, data, doc_type, visibility, classroom_ids, effective_from, replaces_document_id,
           display_title=None):
    """접수만 한다. 같은 기관에 같은 내용이 이미 있으면 그 문서를 돌려준다(created=False, 200)."""
    digest = hashlib.sha256(data).hexdigest()
    display_title = new_display_title(display_title, filename)
    classroom_ids = list(dict.fromkeys(classroom_ids))
    old = in_scope(user, replaces_document_id) if replaces_document_id is not None else None
    with transaction() as connection:
        for classroom_id in classroom_ids:
            scope.classroom_in_scope(user, classroom_id, connection=connection)
        existing = connection.scalar(text("SELECT id FROM documents WHERE org_id=:org AND content_sha256=:sha"),
                                     {"org": user.org_id, "sha": digest})
        if existing is None:
            if old is not None and old["status"] != "active":
                raise ApiError(409, "INVALID_TRANSITION")
            existing = connection.scalar(text("""
                INSERT INTO documents (org_id, title, display_title, doc_type, visibility, source, effective_from, status,
                                       ingest_status, supersedes_id, uploaded_by, content_sha256, is_virtual)
                VALUES (:org, :title, :display, :doc_type, :visibility, 'uploaded', :effective_from, 'active',
                        'running', NULL, :user, :sha, true)
                ON CONFLICT (org_id, content_sha256) DO NOTHING RETURNING id
            """), {"org": user.org_id, "title": filename, "display": display_title, "doc_type": doc_type, "visibility": visibility,
                   "effective_from": effective_from, "user": user.id, "sha": digest})
            created = existing is not None
            if created:
                for classroom_id in classroom_ids:
                    connection.execute(text("""
                        INSERT INTO document_classrooms (document_id, classroom_id, org_id) VALUES (:d, :c, :org)
                        ON CONFLICT DO NOTHING
                    """), {"d": existing, "c": classroom_id, "org": user.org_id})
            else:
                existing = connection.scalar(text("SELECT id FROM documents WHERE org_id=:org AND content_sha256=:sha"),
                                             {"org": user.org_id, "sha": digest})
        else:
            created = False
    if not created:
        prior = in_scope(user, existing)
        if prior["ingest_status"] == "failed":
            if old is not None and old["status"] != "active":
                raise ApiError(409, "INVALID_TRANSITION")
            # 두 요청이 같이 failed를 읽어도 먼저 running으로 바꾼 쪽만 다시 적재한다.
            with transaction() as connection:
                created = connection.scalar(text("""
                    UPDATE documents SET title=:title, display_title=:display, ingest_status='running'
                    WHERE id=:id AND org_id=:org AND ingest_status='failed' RETURNING id
                """), {"title": filename, "display": display_title, "id": existing, "org": user.org_id}) is not None
    if created:
        run_ingest(existing, data, replaces_document_id, prior_type=old["doc_type"] if old else None)
        embedding.index_document(existing)
    with transaction() as connection:
        row = _row(connection, user.org_id, existing)
    return row, created


def rename(user, document_id, display_title):
    """공통 제목만 고친다. 파일 이름(title)과 본문은 그대로다. 고칠 수 있는 사람은 문장별 대상 확인과 같다."""
    from .audience import _allowed

    _allowed(user, document_id)
    with transaction() as connection:
        connection.execute(text("UPDATE documents SET display_title=:title WHERE id=:id AND org_id=:org"),
                           {"title": display_title, "id": document_id, "org": user.org_id})
        return _row(connection, user.org_id, document_id)


def _parsed_from_upload(row, data: bytes) -> ParsedDocument:
    content = extract_text(row["title"], data)
    if content.lstrip().startswith("---"):
        parsed = parse_document(content)
        body, chunks = parsed.body, parsed.chunks
    else:
        body, chunks = content, tuple(split_chunks(content))
    if not chunks:
        raise DocumentFormatError("읽을 내용이 없어요")
    return ParsedDocument(meta=_meta(row), body=body, content_sha256=row["content_sha256"], chunks=tuple(chunks))


def _meta(row) -> DocumentMeta:
    # 충돌 검사의 대상 반 비교는 DB 반 ID 문자열로 한다(빈 목록 = 원 전체)
    return DocumentMeta(id=str(row["id"]), title=row["title"], doc_type=row["doc_type"],
                        kindergarten_id=str(row["org_id"]),
                        classroom_keys=tuple(str(c) for c in (row["classroom_ids"] or [])),
                        effective_from=row["effective_from"] or _today(), visibility=row["visibility"],
                        source=row["source"], is_virtual=row["is_virtual"])


def _others(connection, row, replaces_document_id) -> list[ParsedDocument]:
    """달력 알림을 다시 맞출 때 같이 볼 자료: 같은 기관에서 사용 중(active)이고 적재가 끝난 다른 문서. 새 판이 대신할 옛 판은 뺀다."""
    docs = connection.execute(text("""
        SELECT d.*, ARRAY(SELECT dc.classroom_id FROM document_classrooms dc
                          WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id)) AS classroom_ids
        FROM documents d
        WHERE d.org_id=:org AND d.id<>:id AND d.status='active' AND d.ingest_status='succeeded'
          AND (CAST(:old AS uuid) IS NULL OR d.id<>CAST(:old AS uuid))
    """), {"org": row["org_id"], "id": row["id"], "old": replaces_document_id}).mappings().all()
    out = []
    for doc in docs:
        chunks = connection.execute(text("""
            SELECT chunk_index, location, content FROM document_chunks
            WHERE document_id=:id AND org_id=:org ORDER BY chunk_index
        """), {"id": doc["id"], "org": doc["org_id"]}).mappings().all()
        body = "\n".join(c["content"] for c in chunks)
        out.append(ParsedDocument(meta=_meta(doc), body=body, content_sha256=doc["content_sha256"],
                                  chunks=tuple(Chunk(c["chunk_index"], c["location"] or "", c["content"])
                                               for c in chunks)))
    return out


def run_ingest(document_id, data: bytes, replaces, *, prior_type=None):
    """조각과 뒤에서 할 일을 한 트랜잭션에 저장한다. 실패하면 failed + 이력(tool_failed)."""
    try:
        with transaction() as connection:
            row = connection.execute(text(_ROW.replace("WHERE d.id=:id AND d.org_id=:org", "WHERE d.id=:id")),
                                     {"id": document_id}).mappings().one()
            parsed = _parsed_from_upload(row, data)
            refresh = config.settings.agent_design == "a" and affects_calendar(prior_type, row["doc_type"])
            if refresh:
                # 같은 원의 교체를 직렬화하고 잠금 뒤에 활성 자료를 다시 읽는다.
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                                   dict(key=f"calendar:{row['org_id']}"))
            suspicious_indexes = [chunk.index for chunk in parsed.chunks if suspicious_chunk(chunk.content)]
            for chunk in parsed.chunks:
                connection.execute(text("""
                    INSERT INTO document_chunks (document_id, org_id, chunk_index, location, content)
                    VALUES (:d, :org, :i, :loc, :content)
                """), {"d": document_id, "org": row["org_id"], "i": chunk.index, "loc": chunk.location,
                       "content": chunk.content})
            others = _others(connection, row, replaces) if refresh else []
            connection.execute(text("""
                UPDATE documents SET ingest_status='succeeded', status='active', supersedes_id=:sup WHERE id=:id
            """), {"sup": replaces, "id": document_id})
            if replaces is not None:
                sql = "UPDATE documents SET status='superseded' WHERE id=:id AND org_id=:org"
                params = {"id": replaces, "org": row["org_id"]}
                if refresh:
                    connection.execute(text(sql + " AND status='active' RETURNING id"), params).scalar_one()
                else:
                    connection.execute(text(sql), params)
                carry_events(connection, row["org_id"], replaces, parsed)
            if refresh:
                sync_reminders(connection, row["org_id"], [*others, parsed])
            connection.execute(text("""
                INSERT INTO events (org_id, actor_type, action, detail)
                VALUES (:org, 'system', 'checked', CAST(:detail AS jsonb)) RETURNING id
            """), {"org": row["org_id"], "detail": json.dumps(
                {"document_id": str(document_id), "chunk_count": len(parsed.chunks),
                 "suspicious_chunk_indexes": suspicious_indexes},
                ensure_ascii=False)})
            from app.modules.orchestration.store import enqueue_document
            for kind in ("menu_read", "doc_compare"):
                enqueue_document(connection, row["org_id"], document_id, kind)
    except Exception as error:  # noqa: BLE001 - 어떤 실패든 화면에 failed로 보이게 한다
        message = str(error) if isinstance(error, DocumentFormatError) else "자료를 읽지 못했어요."
        log.warning("자료 적재 실패 %s: %s", document_id, type(error).__name__)
        with transaction() as connection:
            connection.execute(text("UPDATE documents SET ingest_status='failed' WHERE id=:id AND ingest_status='running'"),
                               {"id": document_id})
            connection.execute(text("""
                INSERT INTO events (org_id, actor_type, action, detail)
                SELECT org_id, 'system', 'tool_failed', CAST(:detail AS jsonb) FROM documents WHERE id=:id
            """), {"id": document_id, "detail": json.dumps(
                {"document_id": str(document_id), "code": "UPSTREAM_UNAVAILABLE", "message": message},
                ensure_ascii=False)})
