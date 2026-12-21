"""담당별로 접근 범위를 제한한 읽기 창구예요. 다른 담당의 테이블에는 이 모듈로만 접근해요."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil
from typing import Literal, Protocol

from agents import dates
from agents.graphs import answer
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_sensitive
from app.core import class_photos
from app.core.pii_fields import pii_json, read_event_detail, read_rows
from app.core.calendar import clashing
from app.core.care import care_view
from app.core.config import settings
from app.core.constants import CONSENT_VERSION, SAVED_ANSWER_MIN_SIMILARITY, TONE_READ_LIMIT
from app.core.memory_rules import mask_child_names, prioritized_child_notes
from app.core.note_activities import activity_evidence
from app.core.request_rules import classify
from app.core.schedule import KST, working_day
from app.modules.consultations.slots import rule_bounds
from app.modules.documents import embedding, public_sources, search
from app.modules.documents.tools import DAYS_BEFORE, MAX_QUERY


@dataclass(frozen=True)
class Event:
    id: str
    body: str
    request_types: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    version: int = 1


class Fixtures(Protocol):
    def clock(self, at: datetime) -> type[datetime]: ...
    def forecast(self, day: date) -> dict: ...
    def law_article(self, key: str) -> dict: ...


@dataclass(frozen=True)
class Scope:
    org_id: str
    classroom_id: str
    teacher_id: str
    now: datetime
    fixtures: Fixtures
    child_id: str | None = None
    guardian_id: str | None = None
    request_id: str | None = None
    photo_ids: tuple[str, ...] = ()
    transcript: str = ""
    activities: str = ""
    activity_items: tuple[dict, ...] = ()

    def __post_init__(self):
        if self.now.utcoffset() is None:
            raise ValueError("시간대(timezone) 정보가 필요해요")

    @property
    def today(self):
        return self.now.astimezone(KST).date()

    def day(self, value, before=0, after=0):
        day = date.fromisoformat(value) if value else self.today
        if not -before <= (day - self.today).days <= after:
            raise ValueError("날짜 범위 밖")
        return day


DATE = re.compile(r"(?<!\d)(?:(\d{4})[-./년]\s*)?(\d{1,2})[-./월]\s*(\d{1,2})(?!\d)일?"
                  r"(?:\s*(?:\(([월화수목금토일])(?:요일)?\)|([월화수목금토일])요일))?")


def _words(query):
    words = re.split(r"[\s()（）·ㆍ]+", query)
    return tuple(w for w in words if w)


def _matches(words, content):
    return bool(words) and all(word in content for word in words)


def event_check(sources, query, today):
    """한 행사 이름이 있는 줄의 날짜만 비교해요. 주간 범위 제목과 별도 마감일은 제외해요."""
    words = _words(query)
    facts, conflicts, by_day = [], [], defaultdict(set)
    for row in sources:
        for line in row["content"].splitlines():
            if not _matches(words, line) or line.startswith("#") or ("총연습" in line and "총연습" not in query):
                continue
            match = DATE.search(line)
            fact = {"source": row["source"], "id": row["id"], "line": line.strip()}
            if match:
                year, month, day, short, long = match.groups()
                try:
                    when = date(int(year or today.year), int(month), int(day))
                except ValueError:
                    conflicts.append(dict(fact, kind="invalid_date"))
                    continue
            elif row.get("note_date") and (relative := dates.RELATIVE.search(line)):
                when = dates.resolve(relative.group(), row["note_date"])
                short = long = None
            else:
                continue
            actual = dates.WEEKDAYS[when.weekday()]
            fact.update(date=str(when), weekday=actual)
            facts.append(fact)
            by_day[when].add(row.get("document_id", row["id"]))
            if (short or long) and (short or long) != actual:
                conflicts.append(dict(fact, kind="weekday", written=short or long))
    for day in sorted(by_day):
        clash = clashing(by_day, day)
        if clash and day == clash[0]:
            values = list(map(str, clash))
            conflicts.append({"kind": "date", "dates": values, "ids": [f["id"] for f in facts if f["date"] in values]})
    return {"facts": facts, "conflicts": conflicts}


def group_inquiries(rows):
    groups = defaultdict(list)
    for row in rows:
        topic = row["topic_key"] or classify("inquiry", row["body"])["topic_key"]
        groups[topic].append(str(row["id"]))
    return [{"topic": key, "count": len(ids), "request_ids": ids} for key, ids in sorted(groups.items())]


def _vector(query):
    vectors = embedding.embed([query]) if embedding.enabled() else []
    return json.dumps(vectors[0]) if vectors and len(vectors[0]) == 1024 else None


class Ports:
    def __init__(self, scope, engine, event, job):
        self.s, self.engine, self.event, self.job = scope, engine, event, job
        self.complaint = job == "complaint"
        self.params = {"org": scope.org_id, "class": scope.classroom_id, "teacher": scope.teacher_id,
                       "child": scope.child_id, "parent": scope.guardian_id, "today": scope.today, "now": scope.now}
        self.found, self.memory, self.candidates = [], {}, []
        self._authorize()

    def _rows(self, sql, *, reads=(), **params):
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(pii_json(sql, reads=reads), self.params | params).mappings()]

    def _authorize(self):
        rows = self._rows("""
            SELECT 1 FROM public.classroom_staff s JOIN public.users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
            WHERE s.org_id=:org AND s.classroom_id=:class AND s.user_id=:teacher AND u.is_active AND u.role='teacher'
              AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
              AND (CAST(:child AS uuid) IS NULL OR EXISTS (SELECT 1 FROM public.children c
                   WHERE c.org_id=:org AND c.classroom_id=:class AND c.id=:child))
              AND (CAST(:parent AS uuid) IS NULL OR EXISTS (SELECT 1 FROM public.child_guardians
                   WHERE org_id=:org AND child_id=:child AND user_id=:parent))
        """)
        if not rows or (self.event.request_types and not self.s.guardian_id):
            raise PermissionError("범위를 확인할 수 없어요")

    def _collect(self, chunks):
        self.found.append(chunks)
        return chunks

    def _chunks(self, types, vector=None):
        return self._rows("""
            SELECT d.doc_type AS source,d.id AS document_id,c.id,c.content,d.title AS document_title,
                   c.location,d.effective_from,
                   CASE WHEN c.embedding_version=:version THEN 1-(c.embedding <=> CAST(:vector AS vector)) END AS similarity
            FROM design_a.documents d JOIN design_a.document_chunks c ON (c.org_id,c.document_id)=(d.org_id,d.id)
            WHERE d.org_id=:org AND d.doc_type::text=ANY(:types) AND d.status='active'
              AND d.ingest_status='succeeded' AND (d.effective_to IS NULL OR d.effective_to>=:today)
              AND (CAST(:parent AS uuid) IS NULL OR d.visibility IN ('parents','all'))
              AND (NOT EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org)
                OR EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org
                           AND dc.classroom_id=:class))
            ORDER BY c.id
        """, reads=('document_title=documents.title', 'document_chunks.location', 'document_chunks.content'), types=types, vector=vector, version=embedding.VERSION)

    def documents(self, doc_type: Literal["notice", "schedule", "menu", "policy"], query: str):
        """통신문·일정·식단·규정 중 하나에서 근거를 최대 8개 찾아요. 대상 이름의 핵심어 한 낱말로 검색하고 원문에서 대상을 확인하세요."""
        if self.complaint and doc_type in ("menu", "schedule"):
            raise PermissionError("민원 조회 범위 밖")
        if len(query) > MAX_QUERY:
            raise ValueError("검색 범위 밖")
        tokens = _words(query)
        if not tokens:
            return self._collect([])
        query = " ".join(tokens)
        words, ranked, related = search.terms(query), [], []
        for row in self._chunks([doc_type], _vector(query)):
            content, title, loc = row["content"], row["document_title"], row["location"] or ""
            if suspicious_chunk(content):
                continue
            score = search.score(words, title, loc, content)
            exact = len(tokens) == 1 or _matches(tokens, content)
            if not exact and (self.job not in ("inquiry", "complaint") or not score):
                continue
            if row["similarity"] is not None:
                score = round((score + max(0, row["similarity"])) / 2, 3)
            if score > 0:
                pool = ranked if exact else related
                pool.append(dict(chunk_id=row["id"], document_title=title, location=loc or "본문",
                                 effective_from=row["effective_from"], content=content, score=score))

        # 여러 낱말이 모두 든 조각이 없을 때만 일부 낱말이 맞는 후보를 보여 줘요.
        ranked = ranked or related

        def upcoming(r):
            return (r["effective_from"] or date.min) > self.s.today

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
        return self._collect(picked)

    def _mask(self, body, *, all_names=False):
        roster = read_rows(self._rows("SELECT display_name,id=:child AS own FROM public.children WHERE org_id=:org"), "children")
        own = {r["display_name"] for r in roster if r["own"] and not all_names}
        return mask_child_names(body, [r["display_name"] for r in roster if r["display_name"] not in own])

    def _tones(self):
        return self._rows("""SELECT kind,content FROM design_a.memories WHERE org_id=:org AND owner_id=:teacher
            AND kind='tone' AND deleted_at IS NULL AND confirm_status='confirmed'
            ORDER BY created_at DESC,id DESC LIMIT :limit""", reads=("memories.content",), limit=TONE_READ_LIMIT)

    def _child_notes(self, child):
        rows = self._rows("""SELECT kind,content,structured FROM design_a.memories
            WHERE org_id=:org AND child_id=:target AND kind='care_note' AND confirm_status='confirmed'
            AND deleted_at IS NULL AND NOT (structured ? 'superseded_by') ORDER BY created_at DESC,id DESC""",
                          reads=("memories.content", "memories.structured"), target=child)
        return prioritized_child_notes((r["kind"], r["content"], (r["structured"] or {}).get("category")) for r in rows)

    def _prior_answer(self):
        vector = _vector(mask_sensitive(self._mask(self.event.body, all_names=True)))
        if not vector:
            return None
        rows = self._rows("""
            SELECT sa.question,sa.answer,sa.created_at AS approved_at FROM design_a.saved_answers sa
            WHERE sa.org_id=:org AND (sa.classroom_id IS NULL OR sa.classroom_id=:class)
              AND sa.status='active' AND sa.embedding_model=:model AND sa.embedding_version=:version
              AND 1-(sa.question_embedding <=> CAST(:vector AS vector))>=:threshold
              AND EXISTS (SELECT 1 FROM design_a.saved_answer_sources s WHERE s.org_id=:org AND s.saved_answer_id=sa.id)
              AND NOT EXISTS (
                SELECT 1 FROM design_a.saved_answer_sources s JOIN design_a.documents d ON (d.id,d.org_id)=(s.document_id,s.org_id)
                WHERE s.org_id=:org AND s.saved_answer_id=sa.id AND (
                  d.status<>'active' OR d.ingest_status<>'succeeded' OR d.visibility NOT IN ('parents','all')
                  OR d.effective_from>:today OR d.effective_to<:today
                  OR (EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.org_id=:org AND dc.document_id=d.id)
                      AND NOT EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.org_id=:org
                                      AND dc.document_id=d.id AND dc.classroom_id=:class))))
            ORDER BY sa.question_embedding <=> CAST(:vector AS vector),sa.created_at DESC,sa.id LIMIT 1
        """, reads=("saved_answers.question", "saved_answers.answer"), model=embedding.MODEL, version=embedding.VERSION, vector=vector, threshold=SAVED_ANSWER_MIN_SIMILARITY)
        return rows[0] if rows else None

    def memories(self):
        """승인된 말투·선호·돌봄 기억과 비슷한 승인 답변을 참고해요. 사실 근거로 인용하지 않아요."""
        self.memory = {"memories": self._tones()}
        if self.s.guardian_id:
            self.memory["preferences"] = self._rows("""
                SELECT kind,content,structured FROM design_a.memories WHERE org_id=:org AND owner_id=:parent
                AND kind='preference' AND child_id IS NULL AND confirm_status='confirmed'
                AND deleted_at IS NULL AND NOT (structured ? 'superseded_by') ORDER BY created_at DESC,id DESC LIMIT 5""", reads=("memories.content", "memories.structured"))
        if self.s.child_id and not self.complaint:
            self.memory["child_notes"] = self._child_notes(self.s.child_id)
        if self.job == "inquiry":
            self.memory["prior_answer"] = self._prior_answer()
        return self.memory

    def calendar(self, query: str):
        """행사 이름 한 가지로 일정표와 통신문 원문을 읽어요. query에는 행사 이름의 핵심어 한 낱말만 넣어요."""
        types = ["notice"] if self.complaint else ["notice", "schedule"]
        words = _words(query)
        return [{k: r[k] for k in ("source", "document_id", "id", "content")} for r in self._chunks(types)
                if _matches(words, r["content"]) and not suspicious_chunk(r["content"])]

    def schedule_read(self):
        """같은 사건·회차·대상의 행사 점검 근거와 충돌 내역을 읽어요."""
        if self.complaint:
            raise PermissionError("민원에서는 일정·알림장 점검 근거를 읽을 수 없어요")
        rows = self._rows("""
            SELECT facts,conflicts,held FROM design_a.event_checks
            WHERE event_id=:event AND version=:version AND org_id=:org AND classroom_id=:class
              AND ARRAY[child_id,guardian_id]=ARRAY[CAST(:child AS uuid),CAST(:parent AS uuid)]
            ORDER BY id
        """, event=self.event.id, version=self.event.version)
        if self.job == "correction":
            # 한 사건에서 여러 행사를 점검해도 날짜가 맞는 다른 행사는 정정 근거에 섞지 않아요.
            rows = [r for r in rows if r["conflicts"]] or rows
        return {"facts": [f for r in rows for f in r["facts"]],
                "conflicts": [c for r in rows for c in r["conflicts"]], "held": any(r["held"] for r in rows)}

    def open_cards(self):
        """이 범위에서 아직 처리되지 않은 카드의 종류와 초안을 찾아 중복 정정과 안내를 막아요."""
        rows = self._rows("""
            SELECT c.id,c.kind,c.status,c.draft,c.version,c.event_id,r.type AS request_type FROM design_a.cards c
            LEFT JOIN (
                SELECT org_id,id,classroom_id,child_id,requester_id,type FROM design_a.inquiries
                UNION ALL SELECT org_id,id,classroom_id,child_id,requester_id,type FROM design_a.care_requests
                UNION ALL SELECT org_id,id,classroom_id,child_id,requester_id,type FROM design_a.consult_requests
            ) r ON c.event_id IS NULL AND (c.org_id,c.request_id)=(r.org_id,r.id)
            LEFT JOIN design_a.daily_note_inputs i ON (c.org_id,c.subject_id)=(i.org_id,i.id)
              AND c.subject_type='daily_note_batch'
            WHERE c.org_id=:org AND c.status IN ('unassigned','pending','in_review','on_hold')
              AND coalesce(c.classroom_id,r.classroom_id,i.classroom_id)=:class
              AND (CAST(:child AS uuid) IS NULL OR coalesce(c.child_id,r.child_id)=:child)
              AND (CAST(:parent AS uuid) IS NULL OR coalesce(c.guardian_id,r.requester_id)=:parent)
              AND (NOT :complaint OR r.type='complaint' OR c.event_id IS NULL OR c.draft->>'purpose'='correction')
            ORDER BY c.created_at,c.id
        """, complaint=self.complaint)
        for row in rows:
            if row.pop("event_id") is None:
                row["draft"] = read_rows([row], "cards")[0]["draft"]
        return [r for r in rows if r.pop("request_type") == "complaint" or not self.complaint or (r["draft"] or {}).get("purpose") == "correction"]

    def _child_day(self, value):
        if not self.s.child_id or self.complaint:
            raise PermissionError("개인 기록 범위 밖")
        return self.s.day(value, before=DAYS_BEFORE)

    def child_records(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)의 이 아이 관찰 기록을 찾아요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT id,body FROM design_a.daily_records WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND note_date=:day AND deleted_at IS NULL ORDER BY created_at DESC,id LIMIT 3""", reads=('daily_records.body',), day=day)
        return self._collect([chunk for r in rows if (chunk := answer.record_chunk(r["id"], day, self._mask(r["body"])))])

    def daily_notes(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)에 보낸 이 아이 알림장을 읽어요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT n.id,n.content FROM design_a.daily_notes n JOIN design_a.daily_note_inputs i
            ON (i.id,i.org_id)=(n.input_id,n.org_id) WHERE n.org_id=:org AND i.classroom_id=:class
            AND n.child_id=:child AND n.status='sent' AND n.note_date=:day ORDER BY n.id""", reads=("daily_notes.content",), day=day)
        return self._collect([chunk for r in rows if (chunk := answer.note_chunk(r["id"], day, r["content"]))])

    def care(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루의 투약·귀가 상태를 읽어요. 오늘 배정된 투약·귀가 중 아직 처리되지 않은 건은 needs_info 카드를 자동으로 남겨요."""
        from .services.note import care_review

        day = self._child_day(date)
        rows = self._rows("""SELECT id,type,body,status,care_detail,care_history
            FROM design_a.care_requests WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND type IN ('medication','pickup') AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent)
            AND created_at<=:now ORDER BY created_at DESC,id""", reads=('requests.body', 'requests.care_detail'), day=day)
        for r in rows:
            r["care_history"] = [dict(e, detail=read_event_detail(e)) for e in r["care_history"]]
        rows = [r for r in rows if r["body"] and not suspicious_chunk(r["body"])]
        if self.job in ("medication", "pickup") and day == self.s.today and hasattr(self, "dispatch"):
            care_review(self, rows)
        return self._collect([dict(chunk_id=None, source="care_request", request_id=str(r["id"]), request_date=str(day),
                                   title=r["type"], content=f"{self._mask(r['body'])} (처리: {r['status']})", score=1.0)
                              for r in rows[:5]])

    def event_check(self, query: str):
        """행사 핵심어 한 낱말로 일정표·통신문·알림장의 날짜와 실제 요일을 대조해 근거와 충돌을 돌려줘요."""
        rows = self.calendar(query)
        notes = self._rows("""SELECT n.id,n.content,n.note_date FROM design_a.daily_notes n JOIN design_a.daily_note_inputs i
            ON (i.org_id,i.id)=(n.org_id,n.input_id) WHERE n.org_id=:org AND i.classroom_id=:class
              AND n.note_date BETWEEN :since AND :today AND (CAST(:child AS uuid) IS NULL OR n.child_id=:child)
              AND (CAST(:parent AS uuid) IS NULL OR n.status='sent') ORDER BY n.note_date,n.id""",
                           reads=("daily_notes.content",), since=self.s.today - timedelta(days=DAYS_BEFORE))
        for row in notes:
            for item in row["content"].get("items", []):
                line = item.get("value") or ""
                if item["key"] in ("day", "supplies") and not suspicious_chunk(line):
                    rows.append(dict(source="daily_note", id=str(row["id"]), content=line, note_date=row["note_date"]))
        return event_check(rows, query, self.s.today)

    def group_inquiries(self):
        """최근 14일 같은 주제 문의를 건수와 요청 ID로 묶어요."""
        rows = self._rows("""SELECT id,topic_key,body FROM design_a.inquiries WHERE org_id=:org AND classroom_id=:class
            AND type='inquiry' AND created_at BETWEEN :since AND :now
            AND (CAST(:child AS uuid) IS NULL OR child_id=:child)
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent) ORDER BY created_at,id""", reads=('requests.body',),
                          since=self.s.now - timedelta(days=DAYS_BEFORE))
        return group_inquiries(rows)

    def consult_slots(self, date: str):
        """오늘부터 14일 이내 하루(YYYY-MM-DD)의 겹치지 않는 30분 상담 가능 시간을 최대 세 개 찾아요."""
        self.candidates = []
        day = self.s.day(date, after=14)
        if not working_day(day):
            return []
        rules = self._rows("""SELECT rule_json FROM design_a.memory_rules WHERE org_id=:org AND owner_id=:teacher
            AND status='active' AND reason_code='slot_unavailable' ORDER BY created_at,id""", reads=("memory_rules.rule_json",))
        opening, closing = (datetime.combine(day, t, KST) for t in settings.work_hours)
        start, end = rule_bounds([r["rule_json"] for r in rules], day, opening, closing)
        interval = timedelta(minutes=30)
        start = opening + ceil((start-opening)/interval)*interval
        times = [start + i*interval for i in range((end-start)//interval)]
        self.candidates = self._rows("""
            SELECT DISTINCT ON (t.start) t.start,t.start+interval '30 minutes' AS end,r.id AS room_id,r.name AS room
            FROM design_a.rooms r CROSS JOIN (SELECT unnest(CAST(:times AS timestamptz[])) AS start) t
            WHERE r.org_id=:org AND r.is_active AND t.start>:now
              AND NOT EXISTS (SELECT 1 FROM design_a.staff_busy b WHERE b.org_id=:org AND b.user_id=:teacher
                  AND b.period && tstzrange(t.start,t.start+interval '30 minutes','[)'))
              AND NOT EXISTS (SELECT 1 FROM design_a.consult_bookings b WHERE b.org_id=:org AND b.status='confirmed'
                  AND (b.teacher_id=:teacher OR b.room_id=r.id)
                  AND tstzrange(lower(b.period),coalesce(b.expected_end_at,upper(b.period)),'[)')
                      && tstzrange(t.start,t.start+interval '30 minutes','[)'))
              AND NOT EXISTS (SELECT 1 FROM design_a.consult_slots s JOIN design_a.cards c
                  ON (c.id,c.org_id)=(s.card_id,s.org_id) WHERE s.org_id=:org
                  AND (c.request_id=:request OR (s.status='chosen_by_parent' AND s.chosen_at>:now-interval '24 hours'
                      AND (s.teacher_id=:teacher OR s.room_id=r.id)))
                  AND s.period && tstzrange(t.start,t.start+interval '30 minutes','[)'))
            ORDER BY t.start,r.id LIMIT 3
        """, times=times, request=self.s.request_id)
        return self.candidates

    def consult_history(self):
        """이 아이와 담당 교사의 상담 일정과 확인된 비공개 요약을 읽어요."""
        if not self.s.child_id or (self.s.guardian_id and "consultation" not in self.event.request_types):
            raise PermissionError("상담 범위 밖")
        return self._rows("""SELECT b.id,lower(b.period) AS start,b.status,n.content FROM design_a.consult_bookings b
            JOIN design_a.consult_requests r ON (r.org_id,r.id)=(b.org_id,b.request_id)
            LEFT JOIN design_a.consult_notes n ON (n.org_id,n.booking_id)=(b.org_id,b.id) AND n.status='confirmed'
            WHERE b.org_id=:org AND b.teacher_id=:teacher AND r.classroom_id=:class AND r.child_id=:child
              AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent) ORDER BY start DESC,b.id LIMIT 5""", reads=("consultation_notes.content",))

    def photo_results(self):
        """그날 반 사진에 저장된 얼굴 인식 결과·공개 동의·공개 가능 여부를 읽어요. 사진 원본은 열지 않아요."""
        s = self.s
        if s.guardian_id:
            raise PermissionError("교직원 전용")
        rows = self._rows("""SELECT id,status FROM design_a.photos WHERE org_id=:org AND classroom_id=:class
            AND taken_on=:today AND status<>'removed' ORDER BY id""")
        rows = [p for p in rows if not s.photo_ids or str(p["id"]) in s.photo_ids]
        consent = self._rows("""
            SELECT c.id AS child_id,bool_or(u.item='child_face') AS face,
                   count(DISTINCT u.item) FILTER (WHERE u.item IN ('ai_processing','child_info'))=2 AS ai
            FROM public.children c LEFT JOIN public.child_guardians g ON (c.id,c.org_id)=(g.child_id,g.org_id)
            LEFT JOIN public.user_consents u ON (u.org_id,u.user_id)=(g.org_id,g.user_id) AND u.terms_version=:version
            WHERE c.org_id=:org AND c.classroom_id=:class
            GROUP BY c.id,g.user_id
        """, version=CONSENT_VERSION)
        roster = {r["child_id"] for r in consent}
        agreed = {r["child_id"] for r in consent if r["ai"]}
        consent = {r["child_id"] for r in consent if r["face"]}
        allowed = {str(k) for k in consent if not s.child_id or str(k) == str(s.child_id)}
        faces = self._rows("""SELECT photo_id,child_id,decision,candidates,decided_by FROM design_a.photo_faces
            WHERE org_id=:org AND photo_id=ANY(CAST(:ids AS uuid[])) ORDER BY id""", ids=[p["id"] for p in rows])
        # 전송 검사가 없는 판이나 아이 없음 확인 이력이 없는 복원 사진은 자동 허용하지 않아요.
        can_send = getattr(class_photos, "can_send_to_ai", None)
        if can_send:
            gallery = self._rows("SELECT DISTINCT child_id FROM design_a.face_gallery WHERE org_id=:org")
            teachers = self._rows("""
                SELECT s.user_id FROM public.classroom_staff s JOIN public.users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
                WHERE s.org_id=:org AND s.classroom_id=:class AND u.is_active AND u.role='teacher'
                  AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
            """)
            context = dict(classroom_children=roster, face_consented=consent,
                           gallery_children={r["child_id"] for r in gallery}, teacher_ids={r["user_id"] for r in teachers})
        result = []
        for p in rows:
            found = [f for f in faces if f["photo_id"] == p["id"]]
            visible = [{"decision": f["decision"], "child_id": f["child_id"] if str(f["child_id"]) in allowed else None,
                        "candidates": [c for c in f["candidates"] if c["child_id"] in allowed]} for f in found]
            if s.child_id and not (any(str(f["child_id"]) == str(s.child_id) for f in found)
                                   or any(f["candidates"] for f in visible)):
                continue
            result.append({**p, "faces": visible, "ai_allowed": can_send(found, agreed, **context) if can_send else False,
                           "consent_missing": any(f["child_id"] and f["child_id"] not in consent for f in found),
                           "publishable": p["status"] in ("ready", "published") and bool(found)
                           and all(f["decision"] == "auto" and f["child_id"] for f in visible)})
        return result

    def photo_status(self):
        """그날 반의 전체 사진 수, 흐린 사진 수, 공개 가능 수, 불확실한 얼굴 수를 읽어요. 사진 담당이면 검토안도 자동 저장하고 알림장 담당은 조회만 해요."""
        rows = self.photo_results()
        return {"photo_count": len(rows), "blurry_count": sum(p["status"] == "blurry" for p in rows),
                "publishable_count": sum(p["publishable"] for p in rows),
                "ambiguous_face_count": sum(f["decision"] == "ambiguous" for p in rows for f in p["faces"])}

    def forecast(self, date: str):
        """오늘부터 3일 이내 하루(YYYY-MM-DD)의 등록된 날씨 예보를 찾아요."""
        day = self.s.day(date, after=public_sources.FORECAST_DAYS)
        line = public_sources.forecast_line(day, self.s.fixtures.forecast(day))
        chunk = dict(chunk_id=-day.toordinal(), document_title="시험 예보", content=line, score=1.0)
        if self.job == "event_check":
            chunk["forecast_date"] = str(day)
        return self._collect([chunk])

    def law_article(self, key: Literal["infection", "child_safety"]):
        """감염병·아동 안전 법령의 정리된 요지를 읽어요."""
        law = self.s.fixtures.law_article(key)
        return self._collect([dict(chunk_id=-1 if key == "infection" else -2, document_title=law["topic"]["law_name"],
                                   content=law["data"]["text"], score=1.0)])

    def note_payload(self, supplies):
        s = self.s
        classroom = self._rows("SELECT id,name FROM public.classrooms WHERE org_id=:org AND id=:class")[0]
        roster = read_rows(self._rows("""SELECT id AS child_id,display_name FROM public.children
            WHERE org_id=:org AND classroom_id=:class ORDER BY created_at,id"""), "children")
        requests = defaultdict(list)
        for r in self._rows("""
            SELECT r.id AS request_id,r.child_id,r.type,r.body AS text,r.care_detail,r.care_history
            FROM design_a.care_requests r WHERE r.org_id=:org AND r.classroom_id=:class
              AND (r.created_at AT TIME ZONE 'Asia/Seoul')::date=:today
              AND (CAST(:child AS uuid) IS NULL OR r.child_id=:child)
              AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent)
              AND EXISTS (SELECT 1 FROM public.child_guardians g
                          WHERE (g.child_id,g.org_id,g.user_id)=(r.child_id,r.org_id,r.requester_id))
            ORDER BY r.created_at,r.id
        """, reads=('text=requests.body', 'requests.care_detail')):
            care = care_view([dict(e, detail=read_event_detail(e)) for e in r.pop("care_history")], r["type"], r.pop("care_detail"))
            requests[r.pop("child_id")].append(dict(r, care=care, result_line=care["result_line"]))
        memos = self._rows("""SELECT child_id,body
            FROM design_a.daily_records WHERE org_id=:org AND classroom_id=:class AND note_date=:today
            AND (CAST(:child AS uuid) IS NULL OR child_id=:child) AND deleted_at IS NULL ORDER BY created_at,id""", reads=("daily_records.body",))
        by_child = defaultdict(list)
        for row in memos:
            by_child[row["child_id"]].append(row["body"])
        by_child = {child: "\n".join(lines) for child, lines in by_child.items()}
        children = [dict(c, memo=by_child.get(cid, ""), care_notes=self._child_notes(cid), requests=requests[cid])
                    for c in roster for cid in (c["child_id"],) if not s.child_id or str(cid) == str(s.child_id)]
        menu = self._rows(r"""
            SELECT d.id AS document_id,d.title,c.content AS text
            FROM design_a.documents d JOIN design_a.document_chunks c ON (c.document_id,c.org_id)=(d.id,d.org_id)
            WHERE d.org_id=:org AND d.doc_type='menu' AND d.status='active' AND d.ingest_status='succeeded'
              AND d.visibility IN ('parents','all') AND (d.effective_from IS NULL OR d.effective_from<=:today)
              AND (d.effective_to IS NULL OR d.effective_to>=:today)
              AND (NOT EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org)
                OR EXISTS (SELECT 1 FROM design_a.document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org
                           AND dc.classroom_id=:class))
            ORDER BY d.effective_from DESC NULLS LAST,d.created_at DESC,d.id,c.chunk_index
        """, reads=("documents.title", "text=document_chunks.content"))
        grouped, matches = {}, {}
        for row in menu:
            matches[row["document_id"]] = matches.get(row["document_id"], False) or bool(re.search(r"\|\s*" + str(s.today)[5:] + r"([^0-9]|$)", row["text"]))
            if row["document_id"] in grouped:
                grouped[row["document_id"]]["text"] += "\n" + row["text"]
            else:
                grouped[row["document_id"]] = row.copy()
        menu = sorted(grouped.values(), key=lambda r: not matches[r["document_id"]])[:1]
        payload = dict(input_id=self.event.id, note_date=s.today, classroom=classroom, memories=self._tones(),
                       activities=s.activities, supplies=supplies, activity_items=activity_evidence(s.activity_items),
                       roster_names=[c["display_name"] for c in roster], children=children, menu=menu[0] if menu else None)
        return json.loads(json.dumps(payload, default=str))


class NotePhotos:
    """알림장 작성기가 요청하는 아이별 사진 메타데이터만 열어요."""

    def __init__(self, ports, child):
        self.ports, self.child = ports, child["child_id"]
        self.activities = {}
        for item in ports.s.activity_items:
            for pid in [*item.get("photo_ids", []), item.get("cover_photo_id")]:
                if pid:
                    self.activities.setdefault(str(pid), item)

    def specs(self):
        return [{"name": "child_photos", "description": "그날 이 아이 사진 메타데이터", "args": {"date": "YYYY-MM-DD"}}]

    def call(self, name, args):
        today = str(self.ports.s.today)
        if name != "child_photos" or args not in ({}, {"date": today}):
            raise ValueError("사진 조회 범위 밖")
        if not self.activities:
            return []
        rows = self.ports._rows("""
            SELECT p.id,f.decided_by IS NOT NULL AS confirmed FROM design_a.photos p
            JOIN design_a.photo_faces f ON (f.photo_id,f.org_id)=(p.id,p.org_id)
            JOIN public.children c ON (c.id,c.org_id,c.classroom_id)=(f.child_id,p.org_id,p.classroom_id)
            WHERE p.org_id=:org AND p.classroom_id=:class AND p.taken_on=:today AND p.status<>'removed'
              AND f.child_id=:target AND f.decision='auto' AND p.id=ANY(CAST(:ids AS uuid[]))
              AND (CAST(:child AS uuid) IS NULL OR f.child_id=:child)
              AND EXISTS (SELECT 1 FROM public.child_guardians g JOIN public.user_consents u
                ON (g.org_id,g.user_id)=(u.org_id,u.user_id) WHERE g.org_id=:org AND g.child_id=f.child_id
                AND u.item='child_face' AND u.terms_version=:version)
            ORDER BY p.created_at,p.id LIMIT 10
        """, ids=list(self.activities), target=self.child, version=CONSENT_VERSION)
        return [dict(title=self.activities[pid]["title"], content=self.activities[pid]["text"], photo_id=pid,
                     tag="confirmed" if p["confirmed"] else "auto", source=dict(type="photo", photo_id=pid))
                for p in rows for pid in (str(p["id"]),)]
