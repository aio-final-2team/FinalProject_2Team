"""역할마다 허용한 도구만 노출하고 사건 범위·항목별 근거·실패 기록을 분리해요."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from inspect import Parameter, signature
from time import perf_counter
from types import FunctionType, SimpleNamespace
from typing import Annotated, Literal, Protocol

from pydantic import ConfigDict, Field, create_model

from app.core.pii_fields import pii_json, read_rows
from agents import consultations, dates
from agents.graphs import answer, daily_note, gather
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from agents.llm import ModelError
from app.api.labels import parent_label
from app.core.calendar import clashing
from app.core.memory_rules import mask_child_names
from app.core.request_rules import classify
from app.core.schedule import KST
from app.modules.documents import public_sources
from app.modules.documents.tools import DAYS_BEFORE, MAX_QUERY

from . import ledger, queries
from .dossier import ChildPhotos, day_dossier

CONTROL = ("write_card", "hold", "report_to_supervisor")
READ = ("documents", "calendar", "child_records", "daily_notes", "care", "memories", "open_cards")
ROLE_TOOLS = {
    "photo": (*CONTROL, "photo_results", "photo_status"),
    "note": (*CONTROL, *READ, "note_dossier", "photo_status", "draft_daily_notes"),
    "consult": (*CONTROL, *READ, "case_status", "event_check", "consult_slots", "consult_history",
                "summarize_consultation", "draft_answer", "group_inquiries", "forecast", "law_article"),
}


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


def _bind(func, **dependencies):
    """주입 인자가 없는 기존 함수만 전용 네임스페이스에서 호출해요. 병렬 실행 중에도 모듈 전역 변수는 바뀌지 않아요."""
    local = FunctionType(func.__code__, func.__globals__ | dependencies, func.__name__,
                         func.__defaults__, func.__closure__)
    local.__kwdefaults__ = func.__kwdefaults__
    return local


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


TOOLS = {}
OptionalText = Annotated[str, Field(min_length=0)]
DocumentQuery = Annotated[str, Field(max_length=MAX_QUERY)]
ManualCardKind = Literal["reply_draft", "consult_slots", "director_report", "needs_info", "rule_proposal"]


def tool(func):
    """실행 함수의 인자와 모델에 보여 주는 JSON 스키마를 한 곳에서 정해요."""
    fields = {key: (p.annotation, ... if p.default is Parameter.empty else p.default)
              for key, p in signature(func).parameters.items() if key != "self"}
    schema = create_model(func.__name__, __config__=ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True,
                                                              str_min_length=1), **fields)
    spec = {"name": func.__name__, "description": func.__doc__, "args": schema.model_json_schema()}
    TOOLS[func.__name__] = (spec, schema, func)
    return func


def _protect_target(data):
    if isinstance(data, list):
        for value in data:
            _protect_target(value)
    if isinstance(data, dict):
        if data.keys() & {"org_id", "classroom_id", "child_id", "guardian_id", "requester_id", "teacher_id",
                          "assignee_id", "subject_id", "target", "request_id", "version", "event_id", "status", "note_date", "today"}:
            raise ValueError("대상과 상태는 실행기가 지정해요")
        for value in data.values():
            _protect_target(value)


class Toolbox:
    def __init__(self, scope, engine, event, trace, fail_tool=None, *, job=None):
        self.s, self.engine, self.event, self.trace = scope, engine, event, trace
        self.names, self.fail_tool = ROLE_TOOLS[trace.actor], fail_tool
        self.params = {"org": scope.org_id, "class": scope.classroom_id, "teacher": scope.teacher_id,
                       "child": scope.child_id, "parent": scope.guardian_id, "today": scope.today, "now": scope.now}
        self.checked, self.step, self.dossier = False, 1, None
        self.found, self.memory, self.candidates = defaultdict(list), {}, []
        self.care_reviews = {}
        jobs = event.request_types + event.triggers
        self.job = job or ("complaint" if "complaint" in jobs else next(iter(jobs), None))

    def specs(self):
        return [TOOLS[name][0] for name in self.names]

    def call(self, name, args, *, status="ok"):
        """내부 호출도 같은 경계에서 계측해요. 예외 처리는 해당 항목을 맡은 호출자 몫이에요."""
        record = dict(actor=self.trace.actor, step=self.step, tool=name, args=mask_nested(args), status=status)
        start = perf_counter()
        self.trace.tools.append(record)
        try:
            if name not in self.names:
                raise PermissionError("이 담당에게 허용되지 않은 도구예요")
            if name == "consult_slots":
                self.candidates = []
            _, schema, func = TOOLS[name]
            values = schema.model_validate(args).model_dump()
            if name == self.fail_tool or (name, self.fail_tool) in {("event_check", "calendar"), ("photo_status", "photo_results")}:
                record["tool"] = self.fail_tool
                raise RuntimeError("도구 장애 주입")
            if name not in {"hold", "report_to_supervisor", "forecast", "law_article"}:
                self._authorize()
            result = func(self, **values)
            if isinstance(result, list):
                record["count"] = len(result)
            if name == "event_check":
                record["conflicts"] = mask_nested(result["conflicts"])
            return result
        except Exception as exc:
            record.update(status="error", error_class=type(exc).__name__)
            raise
        finally:
            record["seconds"] = round(perf_counter() - start, 6)

    def _rows(self, sql, *, reads=(), **params):
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(pii_json(sql, reads=reads), self.params | params).mappings()]

    def _authorize(self):
        if self.checked:
            return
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
        self.checked = True

    def _collect(self, chunks):
        groups = self.found[self.job]
        seen = {answer._evidence_key(c) for group in groups for c in group}
        fresh = [c for c in chunks if answer._evidence_key(c) not in seen]
        if fresh:
            groups.append(fresh)
        return chunks

    @tool
    def documents(self, doc_type: Literal["notice", "schedule", "menu", "policy"], query: DocumentQuery):
        """통신문·일정·식단·규정 중 하나에서 최대 8개를 찾아요. 고유한 핵심어 한 낱말로 검색하세요.
        여러 낱말을 모두 담은 조각이 없으면 문의·민원은 일부만 맞는 후보도 보여 줘요. 원문과 날짜를 확인하세요.
        계획은 일정표에서, 실제 활동은 아이 기록에서 각각 찾아보세요. 민원은 통신문과 규정만 조회해요."""
        from .workbenches import consult_reply

        if self.job == "complaint" and doc_type in ("menu", "schedule"):
            raise PermissionError("민원 조회 범위 밖")
        if len(query) > MAX_QUERY:
            raise ValueError("검색 범위 밖")
        parts = _words(query)
        chunks = queries.documents(self, doc_type, parts)
        if not chunks and len(parts) > 1 and self.job in ("inquiry", "complaint"):
            chunks = consult_reply.partial_documents(self, doc_type, parts)
        return self._collect(chunks)

    def _child_day(self, value):
        if not self.s.child_id or self.job == "complaint":
            raise PermissionError("개인 기록 범위 밖")
        return self.s.day(value, before=DAYS_BEFORE)

    def _mask(self, body, *, all_names=False):
        names = read_rows(self._rows("SELECT display_name,id=:child AS own FROM public.children WHERE org_id=:org"), "children")
        own = {r["display_name"] for r in names if r["own"] and not all_names}
        return mask_child_names(body, [r["display_name"] for r in names if r["display_name"] not in own])

    @tool
    def child_records(self, date: OptionalText = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)의 이 아이 관찰 기록을 찾아요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT id,body FROM design_b.daily_records WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND note_date=:day AND deleted_at IS NULL ORDER BY created_at DESC,id LIMIT 3""", reads=("daily_records.body",), day=day)
        return self._collect([chunk for r in rows if (chunk := answer.record_chunk(r["id"], day, self._mask(r["body"])))])

    @tool
    def daily_notes(self, date: OptionalText = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)에 보낸 이 아이 알림장을 읽어요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT n.id,n.content FROM design_b.daily_notes n JOIN design_b.daily_note_inputs i
            ON (i.id,i.org_id)=(n.input_id,n.org_id) WHERE n.org_id=:org AND i.classroom_id=:class
            AND n.child_id=:child AND n.status='sent' AND n.note_date=:day ORDER BY n.id""", reads=("daily_notes.content",), day=day)
        return self._collect([chunk for r in rows if (chunk := answer.note_chunk(r["id"], day, r["content"]))])

    @tool
    def care(self, date: OptionalText = ""):
        """오늘 또는 지난 14일 중 하루의 투약·귀가 상태를 읽어요. 오늘 맡은 투약·귀가 중 아직 처리되지 않은 건은 needs_info 카드를 자동으로 남겨요.
        missing_fields는 비어 있는 투약 항목이에요. 내용을 추측하지 말고 확인 전까지 안내가 어렵다면 hold로 이유를 남겨요."""
        from .workbenches import note

        day = self._child_day(date)
        job = note.care_job(self, day)
        rows = self._rows("""SELECT id,type,body,status,
            CASE WHEN CAST(:job AS text)='medication' THEN care_detail END AS care_detail
            FROM design_b.care_items WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND type IN ('medication','pickup') AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent)
            AND (CAST(:job AS text) IS NULL OR type::text=:job)
            AND (CAST(:request AS uuid) IS NULL OR id=:request) ORDER BY created_at DESC,id LIMIT :limit""",
            reads=("requests.body", "requests.care_detail"), day=day, job=job, request=self.s.request_id if job else None, limit=None if job else 5)
        for row in rows:
            body = row["body"]
            row["body"] = self._mask(body) if body and not suspicious_chunk(body) else None
        missing = note.review_care(self, rows) if job else {}
        chunks = []
        for row in rows:
            fields = missing.get(row["id"])
            if row["body"] or fields:
                status = parent_label(row["status"], row["type"], None)
                chunk = dict(chunk_id=None, source="care_request", request_id=str(row["id"]), request_date=str(day),
                             title=row["type"], content=f"{row['body'] or ''} (처리: {status})", score=1.0)
                if fields:
                    chunk["missing_fields"] = fields
                chunks.append(chunk)
        return self._collect(chunks)

    @tool
    def memories(self):
        """승인된 말투·선호·돌봄 기억과 비슷한 승인 답변을 참고해요. 사실 근거로 인용하지 않아요."""
        memory = {"memories": queries.tones(self)}
        if self.s.guardian_id:
            memory["preferences"] = self._rows("""
                SELECT kind,content,structured FROM design_b.memories WHERE org_id=:org AND owner_id=:parent
                  AND kind='preference' AND child_id IS NULL AND confirm_status='confirmed' AND deleted_at IS NULL
                  AND NOT (structured ? 'superseded_by') ORDER BY created_at DESC,id DESC LIMIT 5
            """, reads=("memories.content", "memories.structured"))
        if self.s.child_id and self.job != "complaint":
            memory["child_notes"] = queries.child_notes(self).get(str(self.s.child_id), [])
        if self.job == "inquiry":
            memory["prior_answer"] = queries.prior_answer(self, mask_sensitive(self._mask(self.event.body, all_names=True)))
        self.memory[self.job] = memory
        return memory

    @tool
    def calendar(self, query: OptionalText = ""):
        """행사 이름 한 가지로 일정표와 통신문 원문을 읽어요. 핵심어 한 낱말만 넣고, 생략하면 14일 안에 다가오는 행사 정보를 읽어요.
        민원에서는 통신문만 읽어요. 문의는 검색어로 찾은 원문을 답변 근거로 모아요.
        예보가 필요하면 먼저 여기서 날짜를 찾아 forecast로 확인해요."""
        words = _words(query)
        result, evidence = [], []
        types = ["notice"] if self.job == "complaint" else ["notice", "schedule"]
        for row in queries.chunks(self, types):
            if query:
                if not _matches(words, row["content"]):
                    continue
                if self.job == "inquiry":
                    evidence.append(dict(chunk_id=row["id"], document_title=row["document_title"],
                                         content=row["content"], score=1.0))
            else:
                for year, month, day, *_ in DATE.findall(row["content"]):
                    try:
                        when = date(int(year or self.s.today.year), int(month), int(day))
                    except ValueError:
                        continue
                    if 0 <= (when - self.s.today).days <= 14:
                        break
                else:
                    continue
            result.append({key: row[key] for key in ("source", "document_id", "id", "content")})
        if evidence:
            self._collect(evidence)
        return result

    @tool
    def event_check(self, query: str):
        """event_check에 행사 핵심어 한 낱말을 넣는다. 일정표·통신문·알림장의 날짜와 요일을 대조해요.
        특정 회차만 점검할 때는 calendar 원문에서 확인한 회차명만 덧붙여요.
        행사 점검은 두 종류 이상에서 일치하면 자동 보고하고 충돌하면 보류해요. 근거가 한 종류 이하면 더 짧게 다시 찾으세요.
        점검 근거가 끝내 부족하면 hold해요. 문의는 검색된 일정표·통신문 원문이 답변 근거에 포함돼요."""
        from .workbenches.consult_case import record_check

        if self.job == "complaint":
            raise PermissionError("개인 기록 범위 밖")
        rows = self.calendar(query)
        notes = self._rows("""SELECT n.id,n.content,n.note_date FROM design_b.daily_notes n JOIN design_b.daily_note_inputs i
            ON (i.org_id,i.id)=(n.org_id,n.input_id) WHERE n.org_id=:org AND i.classroom_id=:class
              AND n.note_date BETWEEN :since AND :today AND (CAST(:child AS uuid) IS NULL OR n.child_id=:child)
              AND (CAST(:parent AS uuid) IS NULL OR n.status='sent') ORDER BY n.note_date,n.id""",
                           reads=("daily_notes.content",), since=self.s.today - timedelta(days=DAYS_BEFORE))
        for row in notes:
            for item in row["content"].get("items", []):
                line = item.get("value") or ""
                if item["key"] in ("day", "supplies") and not suspicious_chunk(line):
                    rows.append(dict(source="daily_note", id=str(row["id"]), content=line, note_date=row["note_date"]))
        result = event_check(rows, query, self.s.today)
        record_check(self, query, result)
        return result

    @tool
    def open_cards(self):
        """이 범위에서 아직 처리되지 않은 카드의 종류와 초안을 찾아 중복 정정과 안내를 막아요. 정정 업무에서는 이번 점검에 해당하는 정정 카드만 보여 줘요."""
        cards = self._open_cards()
        if self.job == "correction":
            ops = self._rows("""
                SELECT pending_correction FROM design_b.event_ops JOIN design_b.cases USING(event_id,version)
                WHERE event_id=:event AND version=:version AND classroom_id=:class
                  AND child_id IS NOT DISTINCT FROM (CAST(:child AS uuid))
                  AND guardian_id IS NOT DISTINCT FROM (CAST(:parent AS uuid))
                  AND (facts<>'[]' OR conflicts<>'[]')
            """, event=self.event.id, version=self.event.version)
            if ops:
                return [c for c in cards if (c["draft"] or {}).get("purpose") != "correction"
                        or c["id"] == ops[0]["pending_correction"]]
        return cards

    def _open_cards(self, *, corrections_only=False):
        rows = self._rows("""
            SELECT c.id,c.kind,c.status,c.draft,c.version,c.event_id FROM design_b.cards c
            LEFT JOIN design_b.threads t ON (c.org_id,c.request_id)=(t.org_id,t.id)
            LEFT JOIN design_b.care_items r ON (c.org_id,c.request_id)=(r.org_id,r.id)
            LEFT JOIN design_b.daily_note_inputs i ON (c.org_id,c.subject_id)=(i.org_id,i.id) AND c.subject_type='daily_note_batch'
            WHERE c.org_id=:org AND c.status IN ('unassigned','pending','in_review','on_hold')
              AND (NOT :corrections_only OR c.event_id IS NULL OR c.purpose='correction')
              AND coalesce(c.classroom_id,t.classroom_id,r.classroom_id,i.classroom_id)=:class
              AND (CAST(:child AS uuid) IS NULL OR coalesce(c.child_id,t.child_id,r.child_id)=:child)
              AND (CAST(:parent AS uuid) IS NULL OR coalesce(c.guardian_id,t.requester_id,r.requester_id)=:parent)
              AND (NOT :complaint OR (t.type='complaint' AND c.kind='reply_draft'))
            ORDER BY c.created_at,c.id
        """, complaint=self.job == "complaint", corrections_only=corrections_only)
        for row in rows:
            if row.pop("event_id") is None:
                row["draft"] = read_rows([row], "cards")[0]["draft"]
        return [r for r in rows if not corrections_only or (r["draft"] or {}).get("purpose") == "correction"]

    @tool
    def case_status(self):
        """이 상담 건의 항목별 상태·근거·남은 일을 읽어요. job은 현재 jobs 중 하나, args={}로 호출하세요."""
        items = self._rows("""
            SELECT i.job,i.status,i.card_id,i.evidence_ids,i.reason FROM design_b.case_items i
            JOIN design_b.cases c USING(event_id,version)
            WHERE i.event_id=:event AND i.version=:version AND c.classroom_id=:class
              AND c.child_id IS NOT DISTINCT FROM (CAST(:child AS uuid))
              AND c.guardian_id IS NOT DISTINCT FROM (CAST(:parent AS uuid)) ORDER BY i.job
        """, event=self.event.id, version=self.event.version)
        return {"items": items, "pending": [r["job"] for r in items if r["status"] == "pending"]}

    @tool
    def group_inquiries(self):
        """최근 14일 같은 주제 문의를 건수와 요청 ID로 묶어요."""
        rows = self._rows("""SELECT id,topic_key,body FROM design_b.threads WHERE org_id=:org AND classroom_id=:class
            AND type='inquiry' AND created_at BETWEEN :since AND :now
            AND (CAST(:child AS uuid) IS NULL OR child_id=:child)
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent) ORDER BY created_at,id""", reads=("requests.body",),
                          since=self.s.now - timedelta(days=DAYS_BEFORE))
        return group_inquiries(rows)

    @tool
    def consult_slots(self, date: str):
        """오늘부터 14일 이내 하루(YYYY-MM-DD)의 겹치지 않는 30분 상담 가능 시간을 최대 세 개 찾아요."""
        from .workbenches import consult_reply

        self.candidates = queries.consult_slots(self, self.s.day(date, after=14))
        consult_reply.check_slots(self)
        return self.candidates

    @tool
    def consult_history(self):
        """이 아이와 담당 교사의 상담 일정과 확인된 비공개 요약을 읽어요. 확정·취소를 구분하세요.
        준비 메모에는 질문과 관련된 약속만 적고, 비교할 날마다 child_records를 조회해 근거 ID를 붙이세요."""
        if self.job == "complaint" or not self.s.child_id or (self.s.guardian_id and "consultation" not in self.event.request_types):
            raise PermissionError("상담 범위 밖")
        rows = self._rows("""SELECT b.id,lower(b.period) AS start,b.status,n.content FROM design_b.consult_bookings b
            JOIN design_b.threads r ON (r.org_id,r.id)=(b.org_id,b.request_id)
            LEFT JOIN design_b.consult_notes n ON (n.org_id,n.booking_id)=(b.org_id,b.id) AND n.status='confirmed'
            WHERE b.org_id=:org AND b.teacher_id=:teacher AND r.classroom_id=:class AND r.child_id=:child
              AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent) ORDER BY start DESC,b.id LIMIT 5""", reads=("consultation_notes.content",))
        for row in rows:
            row["status_label"] = {"confirmed": "확정", "cancelled": "취소", "done": "종료"}.get(row["status"], row["status"])
        if self.job == "consult_prep" and not self.s.guardian_id:
            self.prep_bookings = {str(r["id"]): r["start"].astimezone(KST).strftime("%H:%M") for r in rows
                                  if r["status"] == "confirmed" and r["start"].astimezone(KST).date() == self.s.today}
        return rows

    @tool
    def photo_results(self):
        """얼굴 인식 결과·공개 동의·공개 가능 여부를 읽고, 검토안과 공개 미동의 보류·사람 보고를 자동으로 남겨요."""
        from .workbenches.photo import review

        s = self.s
        if s.guardian_id:
            raise PermissionError("교직원 전용")
        rows = self._rows("""
            SELECT id,status,faces,consent_missing,ai_allowed,publishable,ambiguous_face_count
            FROM design_b.photo_review_queue p WHERE org_id=:org AND classroom_id=:class AND taken_on=:today
              AND (:all_photos OR id=ANY(CAST(:ids AS uuid[])))
              AND (CAST(:child AS uuid) IS NULL OR EXISTS (
                  SELECT 1 FROM design_b.photo_faces f WHERE (f.org_id,f.photo_id)=(p.org_id,p.id) AND f.child_id=:child)
                OR p.faces @> jsonb_build_array(jsonb_build_object('candidates',
                     jsonb_build_array(jsonb_build_object('child_id',CAST(:child AS text))))) )
            ORDER BY id
        """, all_photos=not s.photo_ids, ids=list(s.photo_ids))
        if s.child_id:
            for row in rows:
                for face in row["faces"]:
                    if face["child_id"] != str(s.child_id):
                        face["child_id"] = None
                        row["publishable"] = False
                    face["candidates"] = [c for c in face["candidates"] if c["child_id"] == str(s.child_id)]
        if self.trace.actor == "photo":
            review(self, rows)
        return rows

    @tool
    def photo_status(self):
        """전체 사진 수, 흐린 사진 수, 공개 가능 수, 불확실한 얼굴 수를 읽어요. 사진 담당이면 검토안과 공개 미동의 보류·사람 보고도 남겨요."""
        rows = self.photo_results()
        return {"photo_count": len(rows), "blurry_count": sum(p["status"] == "blurry" for p in rows),
                "publishable_count": sum(p["publishable"] for p in rows),
                "ambiguous_face_count": sum(p["ambiguous_face_count"] for p in rows)}

    @tool
    def forecast(self, date: str):
        """오늘부터 3일 이내 하루(YYYY-MM-DD)의 등록된 날씨 예보를 찾아요. 범위 밖 날짜는 조회하지 말고 문의는 draft_answer로 남기세요."""
        day = self.s.day(date, after=public_sources.FORECAST_DAYS)
        line = public_sources.forecast_line(day, self.s.fixtures.forecast(day))
        return self._collect([dict(chunk_id=-day.toordinal(), document_title="시험 예보", content=line, score=1.0)])

    @tool
    def law_article(self, key: Literal["infection", "child_safety"]):
        """감염병·아동 안전 법령의 정리된 요지를 읽어요."""
        law = self.s.fixtures.law_article(key)
        return self._collect([dict(chunk_id=-1 if key == "infection" else -2, document_title=law["topic"]["law_name"],
                                   content=law["data"]["text"], score=1.0)])

    @tool
    def draft_answer(self):
        """문의·민원 항목에서 조회한 근거로 원래 질문의 답을 작성·검사하고 reply_draft 카드를 남겨요. 같은 카드를 다시 만들지 마세요.
        문의는 필요한 날짜별 기록도 조회하세요. calendar·event_check로 검색한 문서가 부족할 때만 documents로 보완하세요.
        근거가 부족하거나 충돌해도 hold 대신 이 도구를 쓰세요. 초안을 남기고 필요한 보류도 처리해요."""
        from .workbenches import consult_reply

        if self.job == "correction":
            return consult_reply.save_card(self, "reply_draft", {})
        picked = gather._pick(self.found[self.job])
        # 자료를 고르는 일은 바깥 루프가 맡아요. 기존 그래프의 인용 검증·검사·재작성은 유지해요.
        writer = self.trace.model("DOCUMENT")
        attempts = []

        def write(system, user):
            try:
                proposal = writer.json(system, user)
            except ModelError as exc:
                attempts.append("invalid_json" if exc.format else "model_error")
                raise
            # 원문·인용은 버리고 작성 규격에서 확인하는 필드 구조만 남겨요.
            attempts.append({key: type(proposal[key]).__name__ for key in
                             ("text", "evidence", "no_evidence", "conflict", "partial") if key in proposal})
            return proposal

        result = answer.draft_answer(self.event.body, lambda kind, _: picked if kind == "notice" else [],
                                     SimpleNamespace(json=write), self.trace.model("CHECKER"),
                                     today=self.s.today, who=consult_reply.answer_context(self),
                                     reply_card=bool(self.event.request_types),
                                     explain_conflict=not self.event.request_types, **self.memory.get(self.job, {}))
        check = result["check_result"]
        if check["attempt"] == 0:
            self.trace.fallbacks.append({"kind": "draft_answer", "reason": check["issues"][0]["problem"],
                                         "candidates": len(picked), "attempts": attempts})
        return consult_reply.save_card(self, "reply_draft", result, verified=True)

    @tool
    def draft_daily_notes(self, supplies: OptionalText = ""):
        """교사 활동·메모·돌봄 요청과 확인된 준비물로 아이별 daily_note 초안을 작성·검사해 남겨요."""
        from .workbenches import note

        if self.dossier is None or "stop" not in self.dossier:
            self.call("note_dossier", {})
        if self.job != "daily_note":
            raise PermissionError("알림장 마감 업무에서만 사용할 수 있어요")
        if self.dossier.get("stop"):
            return {"count": 0, "needs_check": 0, "held": True, "needs_info": self.dossier["stop"].needs_info}
        payload = self.dossier["payload"] | {"supplies": supplies}

        def toolbox_for(child):
            return ChildPhotos(self, child)

        drafts = daily_note.draft_daily_notes(payload, self.trace.model("DOCUMENT"), self.trace.model("CHECKER"),
                                              workers=1, toolbox_for=toolbox_for, gather_model=self.trace.model("GATHER"))
        for draft in drafts:
            if draft.get("handoff_reason"):
                self.trace.fallbacks.append(draft["handoff_reason"])
            ledger.save_card(self, "daily_note", draft, draft["child_id"])
        note.finish_close(self, len(drafts))
        return {"count": len(drafts), "needs_check": sum(bool(d["open_checks"]) for d in drafts)}

    @tool
    def summarize_consultation(self):
        """실행기가 준 상담 녹취록을 요약하고 건강 등 주의할 발언을 표시한 비공개 상담 기록 초안을 남겨요."""
        from .workbenches import consult_reply

        if self.job == "complaint" or not self.s.transcript or not self.s.child_id or self.s.guardian_id:
            raise PermissionError("담임 교사의 상담 녹취록이 필요해요")
        summarize = _bind(consultations.summarize, OpenAIModel=self.trace.model)
        summary = summarize(self.s.transcript, stub=False, day=self.s.today)
        return consult_reply.save_card(self, "consult_summary", summary)

    @tool
    def write_card(self, kind: ManualCardKind, payload: dict):
        """검토 카드 초안을 남겨요. payload에 text·evidence_ids·purpose를 적어요. consult_slots만 빈 객체로 넘기면 마지막으로 조회한 상담 후보가 담겨요.
        행사 점검은 event_check를 쓰고 reply_draft는 정정 항목에서만 직접 쓰세요. 문의·민원은 draft_answer를 쓰세요.
        상담 준비는 director_report에 근거별 사실과 ID를 적으세요. 이력에서 확인한 오늘의 확정 시간은 자동으로 붙어요."""
        _protect_target(payload)
        if self.job in self.care_reviews:
            return self.care_reviews[self.job]
        if kind == "consult_slots":
            if not self.candidates or payload:
                raise ValueError("조회한 후보만 사용해요")
            payload = {"slots": self.candidates[:3]}
        elif not payload or kind == "daily_note":
            raise ValueError("초안 내용이 필요해요. 알림장은 전용 도구를 사용해요")
        if self.trace.actor == "consult":
            from .workbenches import consult_reply

            return consult_reply.save_card(self, kind, payload)
        return ledger.save_card(self, kind, payload)

    @tool
    def hold(self, reason: str):
        """안내를 보류하고 이유를 기록해요."""
        ledger.hold(self.engine, self.event, self.trace, self.job, reason)
        return {"held": True}

    @tool
    def report_to_supervisor(self, reason: str, needed: str):
        """needed에 새 업무 이름 또는 human을 적어요. 상담 안의 일은 같은 사건철에서 이어가고 나머지는 감독에게 올려요."""
        if self.trace.actor == "consult" and needed in getattr(self.event, "case_jobs", ()):
            from .workbenches import consult_case

            if needed in self.event.blocked:
                return {"error": "감독이 이미 제외한 업무예요"}
            consult_case.add_item(self.engine, self.event, needed)
            return {"case_item": needed}
        ledger.dispatch(self.engine, self.event, "supervisor", needed, self.trace.actor, reason, reported=True)
        self.trace.reports.append({"event_id": self.event.id, "from": self.trace.actor,
                                   "reason": mask_sensitive(reason), "needed": needed})
        return {"reported": True}

    @tool
    def note_dossier(self):
        """오늘 활동·관찰·돌봄·식단·다가오는 행사·사진 요약·기억을 모아 마감 자료를 확인해요."""
        from .workbenches import note

        dossier = day_dossier(self)
        if self.job == "daily_note" and "stop" not in dossier:
            dossier["stop"] = note.check_close(self, dossier)
        payload = dossier["payload"]
        return {"held": bool(dossier.get("stop")), **{k: dossier[k] for k in ("counts", "photos", "calendar")},
                **{k: payload[k] for k in ("activities", "activity_items", "children", "menu", "memories")}}
