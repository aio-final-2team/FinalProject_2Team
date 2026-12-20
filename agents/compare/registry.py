"""비교용 도구 공통 계약. 자료는 케이스 엔진에서만 읽고 초안은 메모리에 남겨요."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from inspect import Parameter, signature
from types import FunctionType, SimpleNamespace
from typing import Literal, Protocol

from pydantic import ConfigDict, create_model
from sqlalchemy import text

from agents import consultations, dates
from agents.graphs import answer, daily_note, gather
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested
from agents.llm import ModelError
from app.api.schemas.actions import CardKind
from app.core import class_photos
from app.core.pii_fields import pii_text
from app.core.calendar import clashing
from app.core.memory_rules import mask_child_names
from app.core.request_rules import classify
from app.core.schedule import KST
from app.modules.consultations import slots
from app.modules.documents import public_sources, search
from app.modules.documents.answer import other_child_names
from app.modules.documents.tools import DAYS_BEFORE, MAX_QUERY
from app.modules.memories import memories, saved_answers
from app.modules.photos import class_photos as photos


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
            raise ValueError("시간대가 필요해요")

    @property
    def today(self):
        return self.now.astimezone(KST).date()

    def day(self, value, before=0, after=0):
        day = date.fromisoformat(value) if value else self.today
        if not -before <= (day - self.today).days <= after:
            raise ValueError("날짜 범위 밖")
        return day


def _bind(func, **dependencies):
    """주입 인자가 없는 기존 함수만 전용 이름 공간에서 호출해요. 병렬 실행 중 모듈 전역은 그대로예요."""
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
                          "assignee_id", "subject_id", "target", "status", "note_date", "today"}:
            raise ValueError("대상과 상태는 실행기가 지정해요")
        for value in data.values():
            _protect_target(value)


class Toolbox:
    def __init__(self, scope, engine, event, trace, names, fail_tool=None):
        self.s, self.engine, self.event, self.trace = scope, engine, event, trace
        self.names, self.fail_tool = tuple(sorted(set(names))), fail_tool
        self.params = {"org": scope.org_id, "class": scope.classroom_id, "teacher": scope.teacher_id,
                       "child": scope.child_id, "parent": scope.guardian_id, "today": scope.today, "now": scope.now}
        self.found, self.memory, self.candidates = [], {}, []
        self.checked = False

    def specs(self):
        return [TOOLS[name][0] for name in self.names]

    def call(self, name, args):
        if name not in self.names:
            raise ValueError("담당 도구 밖")
        _, schema, func = TOOLS[name]
        values = schema.model_validate(args).model_dump()
        if name == self.fail_tool or (name, self.fail_tool) in {("event_check", "calendar"), ("photo_status", "photo_results")}:
            raise RuntimeError("도구 장애 주입")
        if name not in {"write_card", "hold", "report_to_supervisor", "forecast", "law_article"}:
            self._authorize()
        return func(self, **values)

    def _rows(self, sql, *, reads=(), **params):
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(pii_text(sql, reads=reads), self.params | params).mappings()]

    def _authorize(self):
        if self.checked:
            return
        rows = self._rows("""
            SELECT 1 FROM classroom_staff s JOIN users u ON (u.id,u.org_id)=(s.user_id,s.org_id)
            WHERE s.org_id=:org AND s.classroom_id=:class AND s.user_id=:teacher AND u.is_active AND u.role='teacher'
              AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
              AND (CAST(:child AS uuid) IS NULL OR EXISTS (SELECT 1 FROM children c
                   WHERE c.org_id=:org AND c.classroom_id=:class AND c.id=:child))
              AND (CAST(:parent AS uuid) IS NULL OR EXISTS (SELECT 1 FROM child_guardians
                   WHERE org_id=:org AND child_id=:child AND user_id=:parent))
        """)
        if not rows or (self.event.request_types and not self.s.guardian_id):
            raise PermissionError("범위를 확인할 수 없어요")
        self.checked = True

    def _collect(self, chunks):
        self.found.append(chunks)
        return chunks

    @tool
    def documents(self, doc_type: Literal["notice", "schedule", "menu", "policy"], query: str):
        """통신문·일정·식단·규정 중 하나에서 핵심 낱말로 근거를 최대 8개 찾아요."""
        s = self.s
        if len(query) > MAX_QUERY or ("complaint" in self.event.request_types and doc_type not in ("notice", "policy")):
            raise ValueError("검색 범위 밖")
        user = SimpleNamespace(id=s.guardian_id or s.teacher_id, org_id=s.org_id,
                               role="parent" if s.guardian_id else "teacher")
        find = _bind(search.search_documents, transaction=self.engine.connect)
        words = _words(query)
        if not words:
            return self._collect([])
        # 벡터 유사도만 높은 조각이 상위 8개를 차지하기 전에 복합 검색의 후보를 좁혀요.
        allowed = None
        if len(words) > 1:
            allowed = {r["id"] for r in self._chunks([doc_type], words)}
        return self._collect(find(user, s.org_id, doc_type, " ".join(words), s.classroom_id, 8, s.today,
                                  allowed_chunk_ids=allowed)["chunks"])

    def _child_day(self, value):
        if not self.s.child_id or "complaint" in self.event.request_types:
            raise PermissionError("개인 기록 범위 밖")
        return self.s.day(value, before=DAYS_BEFORE)

    def _mask(self, body):
        with self.engine.connect() as conn:
            others = other_child_names(conn, {"child_id": self.s.child_id, "org_id": self.s.org_id})
        return mask_child_names(body, others)

    @tool
    def child_records(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)의 이 아이 관찰 기록을 찾아요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT id,body FROM daily_records WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND note_date=:day AND deleted_at IS NULL ORDER BY created_at DESC,id LIMIT 3""", reads=('daily_records.body',), day=day)
        return self._collect([chunk for r in rows if (chunk := answer.record_chunk(r["id"], day, self._mask(r["body"])))])

    @tool
    def daily_notes(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)에 보낸 이 아이 알림장을 읽어요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT n.id,n.content FROM daily_notes n JOIN daily_note_inputs i
            ON (i.id,i.org_id)=(n.input_id,n.org_id) WHERE n.org_id=:org AND i.classroom_id=:class
            AND n.child_id=:child AND n.status='sent' AND n.note_date=:day ORDER BY n.id""", day=day)
        return self._collect([chunk for r in rows if (chunk := answer.note_chunk(r["id"], day, r["content"]))])

    @tool
    def care(self, date: str = ""):
        """오늘 또는 지난 14일 중 하루(YYYY-MM-DD)의 투약·귀가 요청과 처리 상태를 읽어요."""
        day = self._child_day(date)
        rows = self._rows("""SELECT id,type,body,status FROM requests WHERE org_id=:org AND classroom_id=:class
            AND child_id=:child AND type IN ('medication','pickup') AND (created_at AT TIME ZONE 'Asia/Seoul')::date=:day
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent) ORDER BY created_at DESC,id LIMIT 5""", reads=('requests.body',), day=day)
        return self._collect([dict(chunk_id=None, source="care_request", request_id=str(r["id"]), request_date=str(day),
                                   title=r["type"], content=f"{self._mask(r['body'])} (처리: {r['status']})", score=1.0)
                              for r in rows if r["body"] and not suspicious_chunk(r["body"])])

    @tool
    def memories(self):
        """승인된 말투·선호·돌봄 기억과 유사 승인 답을 참고해요. 사실 근거로 인용하지 않아요."""
        s = self.s
        clock = s.fixtures.clock(s.now)
        with self.engine.connect() as conn:
            self.memory = {"memories": memories.load_tones(conn, s.org_id, s.teacher_id)}
            if s.guardian_id:
                self.memory["preferences"] = memories.load_preferences(conn, s.org_id, s.guardian_id)
            if s.child_id and "complaint" not in self.event.request_types:
                notes = _bind(memories.load_child_notes, datetime=clock)
                self.memory["child_notes"] = notes(conn, s.org_id, s.child_id, s.guardian_id or s.teacher_id)
        if "inquiry" in self.event.request_types:
            mask = _bind(saved_answers.masked, transaction=self.engine.connect)
            find = _bind(saved_answers.find_saved_answer, transaction=self.engine.connect, datetime=clock,
                         masked_question=lambda req: mask(s.org_id, req["body"]))
            self.memory["prior_answer"] = find(dict(org_id=s.org_id, classroom_id=s.classroom_id,
                                                    type="inquiry", body=self.event.body))
        return self.memory

    def _chunks(self, types, words):
        rows = self._rows("""SELECT d.doc_type AS source,d.id AS document_id,c.id,c.content
            FROM documents d JOIN document_chunks c ON (c.org_id,c.document_id)=(d.org_id,d.id)
            WHERE d.org_id=:org AND d.doc_type::text=ANY(:types) AND d.status='active'
              AND d.ingest_status='succeeded' AND (d.effective_to IS NULL OR d.effective_to>=:today)
              AND (CAST(:parent AS uuid) IS NULL OR d.visibility IN ('parents','all'))
              AND (NOT EXISTS (SELECT 1 FROM document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org)
                   OR EXISTS (SELECT 1 FROM document_classrooms dc WHERE dc.document_id=d.id AND dc.org_id=:org
                              AND dc.classroom_id=:class))
            ORDER BY c.id""", types=types)
        return [r for r in rows if _matches(words, r["content"]) and not suspicious_chunk(r["content"])]

    @tool
    def calendar(self, query: str):
        """행사 이름 한 가지로 일정표와 통신문 원문을 읽어요."""
        return self._chunks(["notice", "schedule"], _words(query))

    @tool
    def event_check(self, query: str):
        """행사 핵심어로 일정표·통신문·알림장의 날짜와 실제 요일을 대조해 근거와 충돌을 돌려줘요."""
        rows = self.calendar(query)
        notes = self._rows("""SELECT n.id,n.content,n.note_date FROM daily_notes n JOIN daily_note_inputs i
            ON (i.org_id,i.id)=(n.org_id,n.input_id) WHERE n.org_id=:org AND i.classroom_id=:class
              AND n.note_date BETWEEN :since AND :today AND (CAST(:child AS uuid) IS NULL OR n.child_id=:child)
              AND (CAST(:parent AS uuid) IS NULL OR n.status='sent') ORDER BY n.note_date,n.id""",
                           since=self.s.today - timedelta(days=DAYS_BEFORE))
        for row in notes:
            for item in row["content"].get("items", []):
                line = item.get("value") or ""
                if item["key"] in ("day", "supplies") and not suspicious_chunk(line):
                    rows.append(dict(source="daily_note", id=str(row["id"]), content=line, note_date=row["note_date"]))
        return event_check(rows, query, self.s.today)

    @tool
    def open_cards(self):
        """이 범위의 미결 카드 종류와 초안을 찾아 중복 정정과 안내를 막아요."""
        return self._rows("""SELECT c.id,c.kind,c.status,c.draft,c.version FROM cards c
            LEFT JOIN requests r ON (c.org_id,c.request_id)=(r.org_id,r.id)
            LEFT JOIN daily_note_inputs i ON (c.org_id,c.subject_id)=(i.org_id,i.id) AND c.subject_type='daily_note_batch'
            WHERE c.org_id=:org AND c.status IN ('unassigned','pending','in_review','on_hold')
              AND (r.classroom_id=:class OR (i.classroom_id=:class AND CAST(:child AS uuid) IS NULL))
              AND (CAST(:child AS uuid) IS NULL OR r.child_id=:child)
              AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent) ORDER BY c.created_at,c.id""")

    @tool
    def group_inquiries(self):
        """최근 14일 같은 주제 문의를 건수와 요청 ID로 묶어요."""
        rows = self._rows("""SELECT id,topic_key,body FROM requests WHERE org_id=:org AND classroom_id=:class
            AND type='inquiry' AND created_at BETWEEN :since AND :now
            AND (CAST(:child AS uuid) IS NULL OR child_id=:child)
            AND (CAST(:parent AS uuid) IS NULL OR requester_id=:parent) ORDER BY created_at,id""", reads=('requests.body',),
                          since=self.s.now - timedelta(days=DAYS_BEFORE))
        return group_inquiries(rows)

    @tool
    def consult_slots(self, date: str):
        """오늘부터 14일 이내 하루(YYYY-MM-DD)의 겹치지 않는 30분 상담 후보를 최대 세 개 찾아요."""
        s = self.s
        day = s.day(date, after=14)
        with self.engine.connect() as conn:
            found = slots.find_consult_slots(conn, s.teacher_id, day, org_id=s.org_id, request_id=s.request_id,
                                             rules=slots.slot_rules(conn, s.org_id, s.teacher_id), now=s.now)
        self.candidates = found
        return found

    @tool
    def consult_history(self):
        """이 아이와 담당 교사의 상담 일정과 확인된 비공개 요약을 읽어요."""
        if not self.s.child_id or (self.s.guardian_id and "consultation" not in self.event.request_types):
            raise PermissionError("상담 범위 밖")
        return self._rows("""SELECT b.id,lower(b.period) AS start,b.status,n.content FROM consultation_bookings b
            JOIN requests r ON (r.org_id,r.id)=(b.org_id,b.request_id)
            LEFT JOIN consultation_notes n ON (n.org_id,n.booking_id)=(b.org_id,b.id) AND n.status='confirmed'
            WHERE b.org_id=:org AND b.teacher_id=:teacher AND r.classroom_id=:class AND r.child_id=:child
              AND (CAST(:parent AS uuid) IS NULL OR r.requester_id=:parent) ORDER BY start DESC,b.id LIMIT 5""")

    @tool
    def photo_results(self):
        """그날 반 사진의 저장된 얼굴 판정·동의·공개 가능 여부를 읽어요. 사진 원본은 열지 않아요."""
        s = self.s
        if s.guardian_id:
            raise PermissionError("교직원 전용")
        rows = self._rows("""SELECT id,status FROM class_photos WHERE org_id=:org AND classroom_id=:class
            AND taken_on=:today AND status<>'removed' ORDER BY id""")
        rows = [p for p in rows if not s.photo_ids or str(p["id"]) in s.photo_ids]
        with self.engine.connect() as conn:
            children, consent = photos.context(conn, s.org_id)
            agreed = photos.ai_consented_children(conn, s.org_id)
            faces = photos.faces_of(conn, s.org_id, [p["id"] for p in rows]) if rows else []
        allowed = {str(k) for k, v in children.items() if str(v["classroom_id"]) == str(s.classroom_id)
                   and k in consent and (not s.child_id or str(k) == str(s.child_id))}
        result = []
        for p in rows:
            found = [f for f in faces if f["photo_id"] == p["id"]]
            visible = [{"decision": f["decision"], "child_id": f["child_id"] if str(f["child_id"]) in allowed else None,
                        "candidates": [c for c in f["candidates"] if c["child_id"] in allowed]} for f in found]
            if s.child_id and not any(f["child_id"] or f["candidates"] for f in visible):
                continue
            result.append({**p, "faces": visible, "ai_allowed": class_photos.can_send_to_ai(found, agreed),
                           "consent_missing": any(f["child_id"] and f["child_id"] not in consent for f in found),
                           "publishable": p["status"] in ("ready", "published") and bool(found)
                           and all(f["decision"] == "auto" and f["child_id"] for f in visible)})
        return result

    @tool
    def photo_status(self):
        """그날 반 사진 수·흐림·공개 가능·모호한 얼굴 수를 읽어요."""
        rows = self.photo_results()
        return {"photo_count": len(rows), "blurry_count": sum(p["status"] == "blurry" for p in rows),
                "publishable_count": sum(p["publishable"] for p in rows),
                "ambiguous_face_count": sum(f["decision"] == "ambiguous" for p in rows for f in p["faces"])}

    @tool
    def forecast(self, date: str):
        """오늘부터 3일 이내 하루(YYYY-MM-DD)의 고정 예보를 찾아요."""
        day = self.s.day(date, after=public_sources.FORECAST_DAYS)
        line = public_sources.forecast_line(day, self.s.fixtures.forecast(day))
        return self._collect([dict(chunk_id=-day.toordinal(), document_title="시험 예보", content=line, score=1.0)])

    @tool
    def law_article(self, key: Literal["infection", "child_safety"]):
        """감염병·아동 안전 법령의 고정 요지를 읽어요."""
        law = self.s.fixtures.law_article(key)
        return self._collect([dict(chunk_id=-1 if key == "infection" else -2, document_title=law["topic"]["law_name"],
                                   content=law["data"]["text"], score=1.0)])

    def _card(self, kind, draft, child=None):
        card = {"event_id": self.event.id, "kind": kind, "status": "pending", "version": self.event.version,
                "request_id": self.s.request_id, "classroom_id": self.s.classroom_id,
                "child_id": child or self.s.child_id, "draft": mask_nested(draft)}
        self.trace.cards.append(card)
        return card

    @tool
    def draft_answer(self):
        """앞서 조회한 근거로 원 질문의 답을 작성·검사하고 reply_draft 카드를 남겨요. 다시 쓰지 마세요."""
        picked = gather._pick(self.found)
        # 자료를 고르는 일은 바깥 고리가 맡아요. 기존 그래프의 인용 검증·검사·재작성은 유지해요.
        writer = self.trace.model("DOCUMENT")
        attempts = []

        def write(system, user):
            try:
                proposal = writer.json(system, user)
            except ModelError as exc:
                attempts.append("invalid_json" if exc.format else "model_error")
                raise
            # 원문·인용은 버리고 작성 계약에서 확인하는 필드의 모양만 남겨요.
            attempts.append({key: type(proposal[key]).__name__ for key in
                             ("text", "evidence", "no_evidence", "conflict", "partial") if key in proposal})
            return proposal

        result = answer.draft_answer(self.event.body, lambda kind, _: picked if kind == "notice" else [],
                                     SimpleNamespace(json=write), self.trace.model("CHECKER"),
                                     today=self.s.today, reply_card=bool(self.event.request_types),
                                     explain_conflict=not self.event.request_types, **self.memory)
        check = result["check_result"]
        if check["attempt"] == 0:
            self.trace.fallbacks.append({"kind": "draft_answer", "reason": check["issues"][0]["problem"],
                                         "candidates": len(picked), "attempts": attempts})
        return self._card("reply_draft", result)

    @tool
    def draft_daily_notes(self, supplies: str = ""):
        """교사 활동·메모·돌봄 요청과 확인된 준비물로 아이별 daily_note 초안을 작성·검사해 남겨요."""
        from app.modules.daily_notes import runner
        from app.modules.daily_notes.note_toolbox import NoteToolbox

        s = self.s
        entry = dict(id=self.event.id, org_id=s.org_id, classroom_id=s.classroom_id, note_date=s.today,
                     author_id=s.teacher_id, activities=s.activities, supplies=supplies, child_memos=[],
                     activity_items=s.activity_items)
        with self.engine.connect() as conn:
            payload = runner._payload(conn, entry)
            if s.guardian_id:
                own = set(conn.scalars(text("""SELECT id::text FROM requests WHERE org_id=:org AND classroom_id=:class
                    AND child_id=:child AND requester_id=:parent"""), self.params))
        if s.child_id:
            payload["children"] = [c for c in payload["children"] if c["child_id"] == str(s.child_id)]
        if s.guardian_id:
            for child in payload["children"]:
                child["requests"] = [r for r in child["requests"] if r["request_id"] in own]

        def toolbox_for(child):
            box = NoteToolbox(s.org_id, s.classroom_id, child["child_id"], s.today, activity_items=s.activity_items)
            box.call = _bind(NoteToolbox.call, transaction=self.engine.connect).__get__(box)
            return box

        drafts = daily_note.draft_daily_notes(payload, self.trace.model("DOCUMENT"), self.trace.model("CHECKER"),
                                              workers=1, toolbox_for=toolbox_for, gather_model=self.trace.model("GATHER"))
        for draft in drafts:
            if draft.get("handoff_reason"):
                self.trace.fallbacks.append(draft["handoff_reason"])
            self._card("daily_note", draft, draft["child_id"])
        return {"count": len(drafts), "needs_check": sum(bool(d["open_checks"]) for d in drafts)}

    @tool
    def summarize_consultation(self):
        """실행기가 준 대본을 요약하고 건강 등 주의 발언을 표시한 비공개 상담 기록 초안을 남겨요."""
        if not self.s.transcript or not self.s.child_id or self.s.guardian_id:
            raise PermissionError("담임 대본이 필요해요")
        summarize = _bind(consultations.summarize, OpenAIModel=self.trace.model)
        summary = summarize(self.s.transcript, stub=False, day=self.s.today)
        return self._card("consult_summary", summary)

    @tool
    def write_card(self, kind: CardKind, payload: dict):
        """검토 카드 초안을 남겨요. payload에 text·evidence_ids·purpose를 적어요. consult_slots는 빈 객체로 마지막 조회 후보를 담아요."""
        _protect_target(payload)
        if kind == "consult_slots":
            if not self.candidates or payload:
                raise ValueError("조회한 후보만 사용해요")
            payload = {"slots": self.candidates[:3]}
        elif not payload or kind == "daily_note":
            raise ValueError("초안 내용이 필요해요. 알림장은 전용 도구를 사용해요")
        return self._card(kind, payload)

    @tool
    def hold(self, reason: str):
        """안내를 보류하고 이유를 기록해요."""
        self.trace.holds.append({"event_id": self.event.id, "reason": reason})
        return {"held": True}

    @tool
    def report_to_supervisor(self, reason: str, needed: str):
        """담당 밖의 일과 근거를 감독에게 올려요. needed는 남은 업무 이름 또는 human이에요."""
        self.trace.reports.append({"event_id": self.event.id, "from": self.trace.actor,
                                   "reason": reason, "needed": needed})
        return {"reported": True}
