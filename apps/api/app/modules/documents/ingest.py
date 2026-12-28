"""자료 올리기(DB): 접수 → 뒤에서 조각 나누기·충돌 검사 → 저장 (T20, FR-04·FR-13·NFR-07).

API 3.x `POST /documents`(202)·`GET /documents/{id}`, DB `documents`·`document_chunks`·`document_classrooms`.
- 조각 나누기·충돌 검사는 모델을 부르지 않는 가벼운 일이라 접수 요청 안에서 바로 끝낸다(모의 API와 같음).
  파일 원문 열이 DB에 없어서 뒤 작업(API·Celery 워커)으로 넘기지 않는다. 202 응답의 `ingest_status`는
  `succeeded`·`failed`다. 성공한 자료는 `GET /documents/{id}`로 보고, 새로 올린 자료가 실패하면 행을 남기지 않아
  그 ID의 GET은 404다(실패 이유는 202 응답의 `error`와 이력 `tool_failed`). 무거운 임베딩(T33)은 저장된 조각을 읽어 뒤에서 한다.
- 조각은 `## ` 제목 단위(`parsing.split_chunks`), 제목이 근거 위치(`location`).
- 다른 사용 중 문서와 같은 항목의 날짜·숫자가 다르면 `status = conflict_pending`, 충돌 목록은 이력
  `events(action='checked', detail.conflicts)`에 남긴다(새 표 없이). 사람이 확인하기 전에는 옛 판을 바꾸지 않는다.
- 임베딩(`embedding`)은 비워 둔다. 검색은 낱말 검색(`search.py`)이고, bge-m3는 T33에서 붙인다(11/23 결정).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from uuid import uuid5

from sqlalchemy import text

from app.core import config, scope
from app.core.calendar import affects_calendar
from app.core.db import transaction
from app.core.document_text import extract_text
from app.core.errors import ApiError
from app.core.request_id import active_trace_id
from app.core.schedule import KST
from agents.guardrails.injection import suspicious_chunk

from . import conflicts, embedding
from .calendar import carry_events, sync_reminders
from .conflicts import find_conflicts
from .public_title import new_display_title, public_title
from .parsing import NO_HEADING_LOCATION, Chunk, DocumentFormatError, DocumentMeta, ParsedDocument, parse_document, split_chunks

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
    item["conflicts"] = (row["job_check"] or {}).get("conflicts", [])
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
    """비교 대상: 같은 기관에서 사용 중(active)이고 적재가 끝난 다른 문서. 새 판이 대신할 옛 판은 뺀다."""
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


def _event_date(match, base):
    year, month, day, short, long = match.groups()
    when = conflicts._safe_date(int(year), int(month), int(day)) if year else conflicts._infer_year(int(month), int(day), base)
    return when, short or long, str(when) if when else match.group()


def _event_lines(row, today):
    """달력 목록·표는 항목 이름으로, 서술형 일정은 조각 제목으로 묶는다."""
    from agents.compare.design_a.ports import DATE

    section = row["location"] if row["location"] != NO_HEADING_LOCATION else None
    found = False
    base = row["effective_from"] or today
    for line in row["content"].splitlines():
        label, value = section, line
        if (bullet := conflicts._BULLET.match(line)) and not DATE.search(bullet["label"]):
            label, value = bullet["label"].strip(), bullet["rest"]
            if label in conflicts._META_LABELS:
                continue
            label = row["document_title"] if label in conflicts._GENERIC_LABELS else label
        elif table := conflicts._TABLE_ROW.match(line):
            value, _, rest = table["cells"].partition("|")
            label = rest.partition("|")[0]
        if label and not DATE.search(value) and (bullet or line.lstrip().startswith(("-", "*"))):
            found = True
            yield label, None, ()
        if not label or line.startswith("#") or not (match := DATE.search(value)):
            continue
        dates = [_event_date(match, base)]
        when = dates[0][0]
        _, span, end = value[match.end():].partition("~")
        if span and when:
            # 생략한 월·연도만 시작일에서 채우고 같은 날짜 판독기로 양끝을 읽는다.
            if not DATE.search(end):
                end = f"{when:%Y-%m}-{end.strip()}"
            if last := DATE.search(end):
                dates.append(_event_date(last, when))
        found = True
        yield label, when, dates
    if section and not found:
        yield section, None, ()


def event_calendar(rows, source_id, today, registered_conflicts=()):
    """반별 원문을 행사명으로 모으고 반복 행사는 달력에서 서로 가장 가까운 날짜끼리만 대조한다."""
    from collections import defaultdict
    from app.core.calendar import clashing
    from .tools import MAX_QUERY

    calendar, targets = {}, defaultdict(set)
    for row in rows:
        if suspicious_chunk(row["content"]):
            continue
        doc = row["document_id"]
        for label, day, values in _event_lines(row, today):
            key = conflicts.normalize_label(label)
            if not key or suspicious_chunk(key):
                continue
            if doc == source_id:
                targets[key].add(day)
            if values:
                end = values[-1][2] if len(values) > 1 else ""
                periods = calendar.setdefault(key, {}).setdefault(day, {}).setdefault(doc, {})
                variants = periods.setdefault(end, {})
                written = tuple(v[1] for v in values)
                if any(written):
                    variants.pop((None,) * len(values), None)
                if any(written) or not variants:
                    variants[written] = [dict(document_id=doc, source=row["source"], id=row["chunk_id"],
                                              content=f"{value}({week})" if week and date else value)
                                         for date, week, value in values]
    result = {}
    for key in sorted(targets):
        groups = calendar.get(key, {})
        dates = {day: set(docs) for day, docs in groups.items() if day}

        def paired(day):
            if nearby := clashing(dates, day):
                return nearby
            candidates = {d for d in dates if dates[d].isdisjoint(dates[day])}
            gap = min((abs((d - day).days) for d in candidates), default=0)
            nearest = {d for d in candidates if abs((d - day).days) == gap
                       and all(gap <= abs((d - other).days) for other in dates if dates[d].isdisjoint(dates[other]))}
            return sorted(nearest | {day})

        occasions = sorted({tuple(paired(day)) for day in dates})
        for day in sorted(targets[key], key=str):
            selected_days = paired(day) if day else []
            number = occasions.index(tuple(selected_days)) + 1 if selected_days else len(occasions) + 1
            title = f"{key} · {number}회" if max(len(occasions), len(targets[key])) > 1 else key
            if len(title) > MAX_QUERY:
                result[""] = []
                continue
            selected = selected_days if day else [None]
            ends = {end for d in selected for periods in groups.get(d, {}).values() for end in periods if end}
            # 문서 전체의 충돌 표시는 다른 회차를 가리킬 수 있어 선택한 날짜끼리만 대조한다.
            result[title] = [dict(r, content=f"{r['content']} {title}",
                                  date_disagreement=len(selected_days) > 1 or len(ends) > 1)
                             for d in selected
                             for periods in groups.get(d, {}).values() for variants in periods.values()
                             for values in variants.values() for r in values]
    return result or {"": []}


def event_check_calendar(conn, org, target, source_id):
    """사용 중 자료와 이번 등록 문서만 대조한다. 대기 원문은 일반 검색에 공개하지 않는다."""
    from . import ports

    rows = list(ports._chunks(conn, org, target, ["notice", "schedule"]))
    source = _row(conn, org, source_id)
    if (source and target.guardian_id is None and source["status"] == "conflict_pending"
            and source["ingest_status"] == "succeeded" and source["doc_type"] in ("notice", "schedule")
            and (not source["classroom_ids"] or target.classroom_id in source["classroom_ids"])
            and (not source["effective_to"] or source["effective_to"] >= target.today)):
        rows.extend(conn.execute(text("""
            SELECT document_id,id AS chunk_id,location,content FROM document_chunks
            WHERE org_id=:org AND document_id=:id ORDER BY chunk_index
        """), dict(org=org, id=source_id)).mappings())
        rows = [dict(r, source=source["doc_type"], document_title=source["title"],
                     effective_from=source["effective_from"]) if r["document_id"] == source_id else r for r in rows]
    registered = (source["job_check"] or {}).get("conflicts", []) if source else []
    return event_calendar(rows, source_id, target.today, registered)


def event_staff(connection, org, room, today):
    """배정과 실행 모두 해당 반의 현 담임을 우선하고 없으면 활성 원장이 맡는다."""
    return connection.execute(text("""
        SELECT u.id,u.role FROM users u LEFT JOIN classroom_staff s
          ON (s.org_id,s.user_id)=(u.org_id,u.id) AND s.classroom_id=:room AND s.is_homeroom
          AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
        WHERE u.org_id=:org AND u.is_active AND (u.role='director' OR (u.role='teacher' AND s.user_id IS NOT NULL))
        ORDER BY (u.role='teacher') DESC,s.created_at,u.id LIMIT 1
    """), dict(org=org, room=room, today=today)).first()


def _enqueue_checks(connection, row, version):
    """문서 한 판은 불변이다. 반별로 같은 사건 키를 복구하고 정정 판단은 스케줄에 맡긴다."""
    from app.modules.orchestration.interfaces import Incident, Scope
    from app.modules.orchestration.store import enqueue

    org, document_id = row["org_id"], row["id"]
    rooms = row["classroom_ids"] or connection.scalars(
        text("SELECT id FROM classrooms WHERE org_id=:org ORDER BY id"), {"org": org})
    today = _today()
    for room in rooms:
        incident_id = uuid5(document_id, str(room))
        staff = None if row["classroom_ids"] else event_staff(connection, org, room, today)
        # 둘 다 부재면 배정은 남기고 실행 시 다시 조회한다. 업로더 권한은 다른 반에 쓰지 않는다.
        teacher_id = staff.id if staff and staff.role == "teacher" else None
        target = Scope(org, room, staff.id if staff else row["uploaded_by"], today, teacher_id)
        enqueue(connection, org, Incident(org, incident_id, "event_check", document_id, version, None, target,
                                          active_trace_id.get() or str(incident_id)))


def run_ingest(document_id, data: bytes, replaces, *, prior_type=None):
    """조각·충돌을 한 트랜잭션에 저장한다. 실패하면 failed + 이력(tool_failed)."""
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
            others = _others(connection, row, replaces)
            conflicts = [c.to_dict() for c in find_conflicts(parsed, others)]
            suspicious_indexes = [chunk.index for chunk in parsed.chunks if suspicious_chunk(chunk.content)]
            for chunk in parsed.chunks:
                connection.execute(text("""
                    INSERT INTO document_chunks (document_id, org_id, chunk_index, location, content)
                    VALUES (:d, :org, :i, :loc, :content)
                """), {"d": document_id, "org": row["org_id"], "i": chunk.index, "loc": chunk.location,
                       "content": chunk.content})
            status = "conflict_pending" if conflicts else "active"
            supersedes = replaces if (replaces is not None and not conflicts) else None
            connection.execute(text("""
                UPDATE documents SET ingest_status='succeeded', status=:status, supersedes_id=:sup WHERE id=:id
            """), {"status": status, "sup": supersedes, "id": document_id})
            if supersedes is not None:
                sql = "UPDATE documents SET status='superseded' WHERE id=:id AND org_id=:org"
                params = {"id": supersedes, "org": row["org_id"]}
                if refresh:
                    connection.execute(text(sql + " AND status='active' RETURNING id"), params).scalar_one()
                else:
                    connection.execute(text(sql), params)
                carry_events(connection, row["org_id"], supersedes, parsed)
            if status == "active" and refresh:
                sync_reminders(connection, row["org_id"], [*others, parsed])
            version = connection.scalar(text("""
                INSERT INTO events (org_id, actor_type, action, detail)
                VALUES (:org, 'system', 'checked', CAST(:detail AS jsonb)) RETURNING id
            """), {"org": row["org_id"], "detail": json.dumps(
                {"document_id": str(document_id), "chunk_count": len(parsed.chunks), "conflicts": conflicts,
                 "suspicious_chunk_indexes": suspicious_indexes},
                ensure_ascii=False)})
            from app.modules.orchestration.store import enqueue_menu
            enqueue_menu(connection, row["org_id"], document_id)
            if config.settings.agent_design == "a" and affects_calendar(row["doc_type"]):
                _enqueue_checks(connection, row, version)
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
