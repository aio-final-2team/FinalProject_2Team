"""`search_documents` 도구(DB): 원 자료에서 근거 조각을 찾는다 (T20 → T33, 계약표 4장, API 5.4).

입력: `kindergarten_id`(문맥의 기관 ID 그대로), `doc_type`(notice·schedule·menu·policy·consult_timetable 중 하나), `query`,
백엔드 값 `classroom_id`(학부모 아이의 반; 원 전체 + 그 반 자료만. 교직원은 비움), `top_k`(기본 5).
출력: `chunks[] { chunk_id, document_title, location, effective_from, content, score }`.

낱말 점수(질문을 낱말로 나눠 조각·제목·위치에 몇 개가 나오는지)와 벡터 점수(bge-m3, `document_chunks.embedding`)를 반씩 더해
후보를 넓게 고르고(`POOL`), 후보마다 "이 글에 답이 있나"를 Jev에 물어 다시 줄 세워요(`reorder`). Jev를 못 쓰면 처음 순서 그대로예요.
사용 중(`status = active`)이고 적재가 끝난(`ingest_status = succeeded`) 문서만, 적용 기간 안의 판만 찾아요.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import text

from agents import rerank
from agents.graphs.missed_reads import MEANING, missed, missed_reads
from agents.guardrails.sensitive import mask_sensitive
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.schedule import KST
from agents.guardrails.injection import suspicious_chunk, without_commands
from . import audience, embedding

POOL = 80  # Jev에 물어볼 후보 수. 한 원의 한 종류 자료가 대개 다 들어가요
DOC_TYPES = ("notice", "schedule", "menu", "policy", "consult_timetable")
# 낱말 끝에 붙는 조사·어미. 긴 것부터 떼요
_TAILS = sorted(["은", "는", "이", "가", "을", "를", "에", "에서", "에게", "도", "의", "와", "과", "로", "으로", "까지", "부터",
                 "요", "나요", "까요", "인가요", "인지", "해요", "하나요", "있나요", "없나요", "언제", "뭐예요", "이에요", "예요"],
                key=len, reverse=True)
_STOP = {"언제", "언제부터", "언제까지", "어떻게", "무엇", "뭐", "어디", "알려", "주세요", "궁금", "있어요", "해요",
         "하나", "있나", "되나", "우리", "아이"}


def terms(query: str) -> list[str]:
    """질문을 검색 낱말로. 2글자 이상, 조사를 떼고, 묻는 말은 뺀다. 숫자(12월·24일)는 남긴다."""
    out = []
    for word in re.findall(r"[0-9A-Za-z가-힣]+", query):
        for tail in _TAILS:
            if len(word) > len(tail) + 1 and word.endswith(tail):
                word = word[: -len(tail)]
                break
        if (len(word) >= 2 or word.isdigit()) and word not in _STOP and word not in out:
            out.append(word)
    return out


def score(words: list[str], title: str, location: str, content: str) -> float:
    """찾은 낱말 비율(0~1). 제목·위치에 있으면 조금 더 쳐요."""
    if not words:
        return 0.0
    hay = f"{title}\n{location}\n{content}"
    found = [w for w in words if w in hay]
    bonus = 0.1 * sum(1 for w in found if w in title or w in location)
    return round(min(1.0, len(found) / len(words) + bonus), 3)


def search_documents(user, kindergarten_id: str, doc_type: str, query: str, classroom_id=None, top_k: int = 5,
                     on_date: date | None = None, *, allowed_chunk_ids=None) -> dict:
    if str(kindergarten_id) != str(user.org_id):
        raise ApiError(404, "NOT_FOUND")  # 다른 기관 자료는 있다고도 알리지 않는다
    if doc_type not in DOC_TYPES or not query.strip() or not 1 <= top_k <= 20:
        raise ApiError(422, "VALIDATION_FAILED")
    today = on_date or datetime.now(KST).date()
    vector = query_vector(query)
    with transaction() as connection:
        rows = active_chunks(connection, user.org_id, [doc_type], classroom_id, today,
                             guardian=user.id if user.role == "parent" else None, vector=vector, for_reply=True)
    return {"chunks": reorder(user.org_id, query, rank(rows, query, today, POOL, allowed_chunk_ids), top_k)}


def reorder(org_id, query, ranked, top_k):
    """후보를 '이 글에 답이 있나'의 확률 순으로 다시 세운다. DB 연결을 놓은 뒤 부른다. 같은 확률이면 처음 순서다."""
    if len(ranked) < 2 or not rerank.enabled():
        return ranked[:top_k]
    with transaction() as connection:
        names = connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), {"org": org_id}).all()

    def clean(value):
        return mask_sensitive(mask_child_names(value or "", names))

    scores = rerank.fits(clean(query), [dict(document=clean(row["document_title"]), section=clean(row["location"]),
                                             text=clean(row["content"])[:900]) for row in ranked], rerank.ANSWERS)
    if scores is None:
        return ranked[:top_k]
    order = sorted(range(len(ranked)), key=lambda at: -scores[at])
    return [dict(ranked[at], score=round(scores[at], 3)) for at in order[:top_k]]


def query_vector(query, *, strict=False):
    if not embedding.enabled() or MEANING in (missed_reads.get() or ()):
        return None
    vectors = embedding.embed([query])
    if vectors and len(vectors[0]) == 1024:
        return "[" + ",".join(map(str, vectors[0])) + "]"
    if not missed(MEANING) and strict:
        raise RuntimeError("문서 검색 벡터를 만들지 못했어요")


def active_chunks(connection, org_id, types, classroom_id, today, *, guardian=None, vector=None, ids=None, lock=False,
                  for_reply=False):
    """검색·달력·인용 재검사에 같은 공개 범위와 적용 반을 사용한다."""
    parent = guardian is not None
    allowed_classes = []
    if parent:
        if classroom_id is not None:
            try:
                classroom_id = UUID(str(classroom_id))
            except ValueError as error:
                raise ApiError(404, "NOT_FOUND") from error
        allowed_classes = list(connection.scalars(text("""
            SELECT c.classroom_id FROM child_guardians cg
            JOIN children c ON (c.id, c.org_id)=(cg.child_id, cg.org_id)
            WHERE cg.org_id=:org AND cg.user_id=:user
        """), {"org": org_id, "user": guardian}))
        if classroom_id is not None and classroom_id not in allowed_classes:
            raise ApiError(404, "NOT_FOUND")
    sql = """
        SELECT d.id AS document_id, d.doc_type AS source, ch.id AS chunk_id, d.title AS document_title,
               ch.location, d.effective_from, ch.content,
               CASE WHEN CAST(:vector AS vector) IS NOT NULL AND ch.embedding_version = :version
                    THEN 1 - (ch.embedding <=> CAST(:vector AS vector)) ELSE NULL END AS vector_score
        FROM document_chunks ch JOIN documents d ON (d.id, d.org_id) = (ch.document_id, ch.org_id)
        WHERE d.org_id = :org AND d.doc_type = ANY(:types) AND d.status = 'active' AND d.ingest_status = 'succeeded'
          -- 시행 전 문서(미리 공지한 12월 일정 등)도 찾는다. 기간이 끝난 문서만 뺀다. 같은 점수면 지금 시행 중인 문서가 앞.
          AND (d.effective_to IS NULL OR d.effective_to >= :today)
          AND (NOT :parent OR d.visibility IN ('parents', 'all'))
          AND (CAST(:ids AS bigint[]) IS NULL OR ch.id = ANY(CAST(:ids AS bigint[])))
          -- 다른 자료와 맞춰 보는 중인 새 자료는 답에 아직 안 쓴다. '바꾸기'는 앞 자료가 이미 빠져서 바로 쓴다.
          AND (NOT :settled OR d.supersedes_id IS NOT NULL OR NOT EXISTS (
              SELECT FROM agent_dispatch j WHERE j.org_id = d.org_id AND j.source_kind = 'doc_compare'
                AND j.source_id = d.id::text AND j.status = 'open'))
          AND (NOT :parent OR NOT EXISTS (SELECT 1 FROM document_classrooms dc
                              WHERE (dc.document_id, dc.org_id) = (d.id, d.org_id))
               OR EXISTS (SELECT 1 FROM document_classrooms dc
                          WHERE (dc.document_id, dc.org_id) = (d.id, d.org_id)
                            AND dc.classroom_id = ANY(CAST(:allowed_classes AS uuid[]))))
          AND (CAST(:classroom AS uuid) IS NULL
               OR NOT EXISTS (SELECT 1 FROM document_classrooms dc
                              WHERE (dc.document_id, dc.org_id) = (d.id, d.org_id))
               OR EXISTS (SELECT 1 FROM document_classrooms dc
                          WHERE (dc.document_id, dc.org_id) = (d.id, d.org_id)
                            AND dc.classroom_id = CAST(:classroom AS uuid)))
        ORDER BY ch.id
    """
    params = dict(ids=ids, settled=for_reply and ids is None, org=org_id, types=list(types), today=today, parent=parent, allowed_classes=allowed_classes,
                  classroom=str(classroom_id) if classroom_id else None, vector=vector, version=embedding.VERSION)
    rows = connection.execute(text(sql + (" FOR SHARE OF d, ch" if lock else "")), params).mappings().all()
    # 답의 재료(for_reply)는 시키는 말처럼 보이는 문단만 빼고 남겨서, 뺀 문단이 있다고 담임에게 알린다.
    # 행사 점검·식단·준비물은 원문을 줄마다 읽어 쓰므로, 뺀 자리의 글자나 소제목이 자료가 되지 않게 조각째 뺀다.
    rows = [dict(row, content=without_commands(row["content"])) if for_reply else row
            for row in rows if for_reply or not suspicious_chunk(row["content"])]
    # 사람이 확인한 문장별 대상이 있으면 이 아이에게 해당하는지를 코드가 사실로 붙인다. 조각은 빼지 않는다.
    rows = audience.annotate(connection, org_id, classroom_id, rows)
    if for_reply:  # 자료끼리 다르게 적힌 줄은 원이 확인 중인지, 어느 쪽으로 정했는지를 붙인다.
        from . import compare_review
        rows = compare_review.annotate(connection, org_id, rows, parent=parent,
                                       rooms=[classroom_id] if classroom_id else allowed_classes)
    return rows


def rank(rows, query, today, top_k, allowed_chunk_ids=None):
    words = terms(query)
    ranked = []
    for row in rows:
        if allowed_chunk_ids is not None and row["chunk_id"] not in allowed_chunk_ids:
            continue
        lexical = score(words, row["document_title"], row["location"] or "", row["content"])
        value = round(0.5 * lexical + 0.5 * max(0.0, row["vector_score"]), 3) if row["vector_score"] is not None else lexical
        if value > 0:
            ranked.append({key: row[key] for key in ("chunk_id", "document_title", "location", "effective_from", "content")}
                          | {"location": row["location"] or "본문", "score": value}
                          | {key: row[key] for key in ("audience_lines", "open_lines") if row.get(key)})
    def order(row):
        # 점수가 같으면 지금 시행 중인 문서, 제목·위치에 낱말이 있는 조각, 낱말이 더 많이 나오는 조각, 새 판 순서
        heads = sum((w in row["document_title"]) + (w in row["location"]) for w in words)
        upcoming = row["effective_from"] is not None and row["effective_from"] > today
        return (-row["score"], upcoming, -heads, -sum(row["content"].count(w) for w in words),
                -(row["effective_from"] or date.min).toordinal(), row["chunk_id"])

    ranked.sort(key=order)
    return ranked[:top_k]
