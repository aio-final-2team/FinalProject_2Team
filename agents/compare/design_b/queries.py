"""도구에서 쓰는 문서 검색·기억·빈 시간 조회. 기관과 반은 실행 범위에서만 받아요."""

import json
from datetime import date, datetime, timedelta
from math import ceil

from app.core.config import settings
from app.core.constants import SAVED_ANSWER_MIN_SIMILARITY, TONE_READ_LIMIT
from app.core.memory_rules import prioritized_child_notes
from app.core.schedule import KST, working_day
from app.modules.consultations.slots import rule_bounds
from app.modules.documents import embedding, search
from agents.guardrails.injection import suspicious_chunk


def vector(query):
    vectors = embedding.embed([query]) if embedding.enabled() else []
    return json.dumps(vectors[0]) if len(vectors) == 1 and len(vectors[0]) == 1024 else None


def chunks(box, types, query=None):
    rows = box._rows("""
        SELECT d.doc_type AS source,d.id AS document_id,c.id,c.content,d.title AS document_title,
               c.location,d.effective_from,
               CASE WHEN CAST(:vector AS vector) IS NOT NULL AND c.embedding_version=:version
                    THEN 1-(c.embedding <=> CAST(:vector AS vector)) END AS vector_score
        FROM design_b.documents d JOIN design_b.document_chunks c ON (c.org_id,c.document_id)=(d.org_id,d.id)
        WHERE d.org_id=:org AND d.doc_type::text=ANY(:types) AND d.status='active'
          AND d.ingest_status='succeeded' AND (d.effective_to IS NULL OR d.effective_to>=:today)
          AND (CAST(:parent AS uuid) IS NULL OR d.visibility IN ('parents','all'))
          AND (NOT EXISTS (SELECT 1 FROM design_b.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org)
               OR EXISTS (SELECT 1 FROM design_b.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org
                          AND dc.classroom_id=:class))
        ORDER BY c.id
    """, reads=("document_title=documents.title", "document_chunks.location", "document_chunks.content"), types=types, vector=vector(query) if query else None, version=embedding.VERSION)
    return [r for r in rows if not suspicious_chunk(r["content"])]


def documents(box, doc_type, parts):
    if not parts:
        return []
    query = " ".join(parts)
    words = search.terms(query)
    ranked = []
    for row in chunks(box, [doc_type], query):
        if len(parts) > 1 and not all(w in row["content"] for w in parts):
            continue
        lexical = search.score(words, row["document_title"], row["location"] or "", row["content"])
        sim = row["vector_score"]
        value = round(0.5 * lexical + 0.5 * max(0.0, sim), 3) if sim is not None else lexical
        if value > 0:
            ranked.append(dict(chunk_id=row["id"], document_title=row["document_title"], content=row["content"],
                               effective_from=row["effective_from"], location=row["location"] or "본문", score=value))

    def upcoming(r):
        return (r["effective_from"] or date.min) > box.s.today

    def order(r):
        heads = sum((w in r["document_title"]) + (w in r["location"]) for w in words)
        return (-r["score"], upcoming(r), -heads, -sum(r["content"].count(w) for w in words),
                -(r["effective_from"] or date.min).toordinal(), r["chunk_id"])

    cap = max(4, 8 - sum(not upcoming(r) for r in ranked))
    picked = []
    for row in sorted(ranked, key=order):
        if upcoming(row):
            if not cap:
                continue
            cap -= 1
        picked.append(row)
        if len(picked) == 8:
            break
    return picked


def tones(box):
    return box._rows("""
        SELECT kind,content FROM design_b.memories WHERE org_id=:org AND owner_id=:teacher AND kind='tone'
          AND deleted_at IS NULL AND confirm_status='confirmed' ORDER BY created_at DESC,id DESC LIMIT :limit
    """, reads=("memories.content",), limit=TONE_READ_LIMIT)


def child_notes(box):
    rows = box._rows("""
        SELECT m.child_id::text,m.kind,m.content,m.structured
        FROM design_b.memories m JOIN public.children c ON (c.id,c.org_id)=(m.child_id,m.org_id)
        WHERE m.org_id=:org AND c.classroom_id=:class AND (CAST(:child AS uuid) IS NULL OR m.child_id=:child)
          AND m.kind='care_note' AND m.confirm_status='confirmed' AND m.deleted_at IS NULL
          AND NOT (m.structured ? 'superseded_by') ORDER BY m.created_at DESC,m.id DESC
    """, reads=("memories.content", "memories.structured"))
    return {child: prioritized_child_notes((r["kind"], r["content"], (r["structured"] or {}).get("category")) for r in rows if r["child_id"] == child)
            for child in {r["child_id"] for r in rows}}


def prior_answer(box, question):
    if not (v := vector(question)):
        return None
    rows = box._rows("""
        SELECT sa.question,sa.answer,sa.created_at AS approved_at FROM design_b.saved_answers sa
        WHERE sa.org_id=:org AND (sa.classroom_id IS NULL OR sa.classroom_id=CAST(:class AS uuid))
          AND sa.status='active' AND sa.embedding_model=:model AND sa.embedding_version=:version
          AND 1-(sa.question_embedding <=> CAST(:vector AS vector))>=:threshold
          AND EXISTS (SELECT 1 FROM design_b.saved_answer_sources s WHERE s.org_id=:org AND s.saved_answer_id=sa.id)
          AND NOT EXISTS (
            SELECT 1 FROM design_b.saved_answer_sources s JOIN design_b.documents d ON (d.id,d.org_id)=(s.document_id,s.org_id)
            WHERE s.org_id=:org AND s.saved_answer_id=sa.id AND (
              d.status<>'active' OR d.ingest_status<>'succeeded' OR d.visibility NOT IN ('parents','all')
              OR d.effective_from>:today OR d.effective_to<:today
              OR (EXISTS (SELECT 1 FROM design_b.document_classrooms dc WHERE dc.org_id=:org AND dc.document_id=d.id)
                  AND NOT EXISTS (SELECT 1 FROM design_b.document_classrooms dc WHERE dc.org_id=:org
                          AND dc.document_id=d.id AND dc.classroom_id=CAST(:class AS uuid)))))
        ORDER BY sa.question_embedding <=> CAST(:vector AS vector),sa.created_at DESC,sa.id LIMIT 1
    """, reads=("saved_answers.question", "saved_answers.answer"), model=embedding.MODEL, version=embedding.VERSION, vector=v, threshold=SAVED_ANSWER_MIN_SIMILARITY)
    return rows[0] if rows else None


def consult_slots(box, day):
    if not working_day(day):
        return []
    rules = box._rows("""
        SELECT rule_json FROM design_b.memory_rules WHERE org_id=:org AND owner_id=:teacher
          AND status='active' AND reason_code='slot_unavailable' ORDER BY created_at,id
    """, reads=("memory_rules.rule_json",))
    opening, closing = (datetime.combine(day, t, KST) for t in settings.work_hours)
    start, end = rule_bounds([r["rule_json"] for r in rules], day, opening, closing)
    interval = timedelta(minutes=30)
    start = opening + ceil((start - opening) / interval) * interval
    return box._rows("""
        SELECT DISTINCT ON (t.start) t.start,t.start+interval '30 minutes' AS end,r.id AS room_id,r.name AS room
        FROM (SELECT generate_series(CAST(:start AS timestamptz), CAST(:end AS timestamptz)-interval '30 minutes',
                                    interval '30 minutes') AS start) t CROSS JOIN design_b.rooms r
        WHERE r.org_id=:org AND r.is_active AND t.start>:now
          AND NOT EXISTS (
            SELECT 1 FROM design_b.staff_busy b WHERE b.org_id=:org AND b.user_id=:teacher
              AND b.period && tstzrange(t.start,t.start+interval '30 minutes','[)'))
          AND NOT EXISTS (
            SELECT 1 FROM design_b.consult_bookings b WHERE b.org_id=:org AND b.status='confirmed'
              AND (b.teacher_id=:teacher OR b.room_id=r.id)
              AND tstzrange(lower(b.period),coalesce(b.expected_end_at,upper(b.period)),'[)')
                  && tstzrange(t.start,t.start+interval '30 minutes','[)'))
          AND NOT EXISTS (
            SELECT 1 FROM design_b.consult_slots s WHERE s.org_id=:org AND s.status='chosen_by_parent'
              AND s.chosen_at>:now-interval '24 hours'
              AND (s.teacher_id=:teacher OR s.room_id=r.id)
              AND s.period && tstzrange(t.start,t.start+interval '30 minutes','[)')
              AND NOT EXISTS (SELECT 1 FROM design_b.cards c WHERE c.id=s.card_id AND c.request_id=:request))
          AND NOT EXISTS (
            SELECT 1 FROM design_b.consult_slots s JOIN design_b.cards c ON c.id=s.card_id AND c.org_id=s.org_id
            WHERE c.request_id=:request AND s.period && tstzrange(t.start,t.start+interval '30 minutes','[)'))
        ORDER BY t.start,r.id LIMIT 3
    """, start=start, end=end, request=box.s.request_id)
