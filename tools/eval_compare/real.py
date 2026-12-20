"""실제 경로 측정 진입점. --backend real --design A(실제 A) 또는 B(legacy) --jobs 1."""

import json
import os
import sys
from contextlib import ExitStack, nullcontext
from datetime import datetime
from threading import Lock
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

from app.core.pii_fields import event_query, pii_json, pii_text
from sqlalchemy import text

from tools.eval_compare import env, run

_LOCK = Lock()  # 앱 DB·시계·모델 주입 범위는 프로세스 하나. 조각은 별도 프로세스다.
CONTAINER_PREFIXES = ("yc-asw-25-", "yc-asw-25L-", "yc-asw-26A-", "yc-asw-26L-")


def designs(backend, names):
    design = os.getenv("AGENT_DESIGN")
    allowed = {"a": ("A",), "legacy": ("A", "B")}
    if backend != "real" or names not in allowed.get(design, ()):
        raise ValueError("[TEST] --backend real 및 a는 A, legacy는 A 또는 B 한 칸만 선택해 주세요")
    return {names: sys.modules[__name__]}


def run_case(case, *, fixtures, model_factory):
    from agents.compare import runner
    from agents.compare.registry import _bind

    # 공통 실행기의 원본 DB 복원·입력 변경·사람 선택·합산만 재사용한다.
    execute = _bind(runner.run_case, _step=_bind(runner._step, supervise=_measure))
    with _LOCK:
        row = execute(None, case, fixtures=fixtures, model_factory=model_factory)
    row["agent_design"] = os.environ["AGENT_DESIGN"]
    row["totals"]["auto_messages"] = sum(step.get("auto_messages", 0) for step in row["steps"])
    return row


def _request(event, s):
    from app.core import db
    from app.modules.requests.commands import create_request

    # 실제 창구는 한 유형만 받는다. 복합 글은 첫 유형과 원문 전체를 보내고 감독이 나눈다.
    with db.transaction() as conn:
        key = create_request(conn, UUID(s.org_id), UUID(s.guardian_id), dict(
            client_request_id=str(uuid4()), child_id=s.child_id, type=event.request_types[0], body=event.body))
        conn.execute(text("UPDATE requests SET created_at=:at WHERE id=:id"), dict(at=s.now, id=key))
        conn.execute(text("UPDATE request_messages SET created_at=:at WHERE request_id=:id"), dict(at=s.now, id=key))
    return key


def _document(event, s, teacher, *, legacy=False):
    from app.core import db
    from app.modules.documents import ingest, search

    # shortcut: 사건에 문서 ID가 생기면 반별 자료 검색 대신 그 ID를 쓴다.
    with db.transaction() as conn:
        room = UUID(s.classroom_id)
        rows = search.active_chunks(conn, teacher.org_id, ["schedule", "notice"], room, s.today)
        hits = search.rank(rows, event.body, s.today, 1)
        if not hits:
            return None
        key = next(r["document_id"] for r in rows if r["chunk_id"] == hits[0]["chunk_id"])
        doc = ingest._row(conn, teacher.org_id, key)
        if legacy:
            # 동결 조각을 기존 적재기로 검사하되 다음 단계의 원문·근거 ID는 유지한다.
            body = "\n\n".join(conn.scalars(pii_text("""
                SELECT content FROM document_chunks WHERE document_id=:id ORDER BY chunk_index
            """, reads=('document_chunks.content',)), dict(id=key)))
            with patch.object(ingest, "transaction", lambda: nullcontext(conn)):
                row, created = ingest.upload(teacher, doc["title"] + ".md", body.encode(), doc["doc_type"],
                                             doc["visibility"], [room], doc["effective_from"], key)
            conn.rollback()
            if row["ingest_status"] != "succeeded":
                raise RuntimeError("문서 적재 실패")
            return dict(source_id=key, status=row["status"], created=created,
                        conflicts=len((row["job_check"] or {}).get("conflicts", [])))
        # 가상 원 시드에는 등록자가 없다. 실제 사건의 담임을 해당 자료의 등록자로 둔다.
        conn.execute(text("UPDATE documents SET uploaded_by=:teacher WHERE id=:id AND uploaded_by IS NULL"),
                     dict(teacher=teacher.id, id=key))
        ingest._enqueue_checks(conn, dict(doc, classroom_ids=[room], uploaded_by=teacher.id), event.version)
    return key


def _consult(job, s, teacher):
    from app.core import db
    from app.modules.consultations import notes, preparation

    with db.transaction() as conn:
        booking = conn.scalar(text("""
            SELECT b.id FROM consultation_bookings b JOIN requests r ON r.id=b.request_id
            WHERE b.org_id=:org AND b.teacher_id=:teacher AND b.status='confirmed'
              AND r.child_id=:child AND r.classroom_id=:room
            ORDER BY abs(extract(epoch FROM lower(b.period)-CAST(:at AS timestamptz))), b.id LIMIT 1
        """), dict(org=teacher.org_id, teacher=teacher.id, child=s.child_id, room=s.classroom_id, at=s.now))
        if not booking or job == "consult_prep":
            if booking:
                preparation.enqueue(conn, teacher.org_id, booking)
            return booking
    key = uuid4()
    with notes.edit(teacher, booking) as box:
        if box["note"] or not s.transcript:
            return False  # 예약은 있으므로 예약 없는 담임 지시로 다시 접수하지 않는다.
        box["note"] = dict(id=key, org_id=teacher.org_id, booking_id=booking, created_by=teacher.id,
                           audio_path="fixture", status="pending")
    return key


def _close(s, teacher):
    from fastapi import BackgroundTasks, Response

    from app.api.schemas.actions import NoteCloseIn, NoteDraftIn, NoteRevisionIn
    from app.core import config
    from app.modules.daily_notes import notes, runner

    data = dict(classroom_id=UUID(s.classroom_id), note_date=s.today, supplies="", activities=s.activities,
                activity_items=list(s.activity_items))
    closing = config.settings.agent_design == "a"
    has_activity = bool(s.activities or s.activity_items)
    if not has_activity and not closing:
        return None
    if closing:
        from app.api.routes import resources

        child = UUID(s.child_id) if getattr(s, "child_id", None) else None
        response = Response(status_code=202)
        if has_activity:
            body = NoteRevisionIn(**data, child_id=child)
            batch = resources.propose_note_revision(body, response, BackgroundTasks(), teacher)
        else:
            body = NoteCloseIn(classroom_id=data["classroom_id"], note_date=s.today, child_id=child)
            batch = resources.close_notes(body, response, BackgroundTasks(), teacher)
        created = response.status_code == 202
    else:
        batch, created = notes.draft(teacher, NoteDraftIn(**data), BackgroundTasks())
    if not created:
        return None
    if batch["draft_status"] == "queued":
        runner.run_daily_note_drafts(batch["input_id"])
    return batch["input_id"]


class _Staff:
    """이 단계에서 직접 접수한 영수증만 담당 교사의 상세 조회와 잇는다."""

    def __init__(self):
        self.teachers = {}
        self.slots = {}

    def submit(self, job, event, s, teacher):
        from app.api.schemas.staff_instructions import StaffInstruction
        from app.core.consents import require_complete
        from app.core.features import optional_feature
        from app.modules.orchestration import staff_instructions

        if s.guardian_id or not teacher or str(teacher.org_id) != s.org_id:
            return False
        data = dict(classroom_id=s.classroom_id, child_id=s.child_id, body=event.body)
        if job != "staff_instruction":
            data["work_type"] = job
        if job == "consult_summary":
            if not s.transcript:
                return False
            optional_feature()
            data["transcript"] = s.transcript
        require_complete(teacher)
        key = staff_instructions.submit(teacher, StaffInstruction(**data))
        self.teachers[str(key)] = teacher
        return True

    def detail(self, source, kind, draft):
        from app.modules.orchestration import staff_instructions

        teacher = self.teachers[source]
        if kind == "consult_slots":
            draft["slots"] = self.slots.get(source, [])
        elif kind == "consult_summary":
            draft.update(staff_instructions.summary(teacher, UUID(source))["content"])
        elif kind == "director_report" and draft["purpose"] == "consult_prep":
            _memo(teacher, UUID(source), draft)


def _memo(teacher, key, draft):
    from app.modules.consultations import preparation
    from app.modules.orchestration import staff_instructions

    # 상세 응답은 문자열만 준다. 담임 조회가 반환한 관찰(당일·비교 기간)·확정 요약의 근거만 기록한다.
    read = preparation.records.child_records
    read_history = preparation.records.record_history
    read_summaries = preparation.notes.confirmed_summaries
    ids = []

    def records(*args, **kwargs):
        rows = read(*args, **kwargs)
        ids.extend(r["record_id"] for r in rows)
        return rows

    def history(*args, **kwargs):
        rows = read_history(*args, **kwargs)
        ids.extend(r["record_id"] for r in rows if r)
        return rows

    def summaries(conn, org, teacher_id, bookings):
        lines = read_summaries(conn, org, teacher_id, bookings)
        ids.extend(b for b in bookings if read_summaries(conn, org, teacher_id, [b]))
        return lines

    with (patch.object(preparation.records, "child_records", records),
          patch.object(preparation.records, "record_history", history),
          patch.object(preparation.notes, "confirmed_summaries", summaries)):
        memo = staff_instructions.memo(teacher, key)
    if lines := memo["summaries"] + memo["observations"]:
        draft["text"] = "\n".join(lines)
    draft["evidence_ids"] = [*draft.get("evidence_ids", []), *ids]


def _submit(job, event, s, staff):
    from app.core import db, users
    from app.modules.orchestration import entry
    from app.modules.photos import review

    teacher = users.get_member(UUID(s.teacher_id))
    if job == "request":
        key = _request(event, s)
    elif job == "photo":
        with db.transaction() as conn:
            photos = [conn.execute(text("""
                SELECT * FROM class_photos WHERE id=:id AND org_id=:org AND classroom_id=:room
            """), dict(id=pid, org=s.org_id, room=s.classroom_id)).mappings().one() for pid in s.photo_ids]
            if photos:
                photo = dict(photos[0], photo_ids=tuple(p["id"] for p in photos))
                if s.child_id:
                    photo["child_id"] = UUID(s.child_id)
                review.enqueue(conn, photo, teacher.id)
                review.finish(conn, photo, teacher.id)
        return bool(s.photo_ids)
    elif job == "daily_note":
        return _close(s, teacher)
    elif job == "event_check":
        key = _document(event, s, teacher)
    elif job in ("consult_prep", "consult_summary"):
        key = _consult(job, s, teacher)
        if key is None:
            return staff.submit(job, event, s, teacher)
    elif job in ("inquiry", "staff_instruction"):
        return staff.submit(job, event, s, teacher)
    else:
        return False
    return key and entry.run_source(job, key)


def _classification(conn, key):
    return dict(conn.execute(text("""
        SELECT status,intent,risk_level,urgency,
               (SELECT count(*) FROM request_messages WHERE request_id=:id AND sender_type='agent') AS auto_messages
        FROM requests WHERE id=:id
    """), dict(id=key)).mappings().one())


def _read(conn, step, event, before, target, staff):
    from agents.compare.supervisor import _group

    params = dict(old=before)
    step["sources"] = [dict(x) for x in conn.execute(text("""
        SELECT id,source_kind,source_id,input_version,status FROM agent_dispatch
        WHERE seq IS NULL AND id<>ALL(CAST(:old AS uuid[])) ORDER BY created_at
    """), params).mappings()]
    for source in step["sources"]:
        if source["source_kind"] == "request":
            key = source["source_id"]
            step["classifications"][key] = _classification(conn, UUID(key))
    for row in conn.execute(text("""
        SELECT d.id,d.source_id,d.role,d.work_type,d.status FROM agent_dispatch d
        WHERE d.seq IS NOT NULL AND d.id<>ALL(CAST(:old AS uuid[])) ORDER BY d.created_at,d.seq
    """), params):
        step["dispatches"].append(dict(actor=row.role, jobs=[row.work_type], end=row.status, id=row.id))
        if row.work_type == "correction":
            step["handoffs"].append(dict(job=row.work_type, to=row.role))
        step["holds"].extend(dict(h) for h in conn.execute(pii_json("""
            SELECT code,reason,evidence FROM agent_holds WHERE dispatch_id=:id
        """, reads=('agent_holds.reason', 'agent_holds.evidence')), dict(id=row.id)).mappings())
        for r in conn.execute(pii_json("""
            SELECT r.*,c.draft,c.request_id,c.status AS public_status,n.content AS note,t.content AS consultation
            FROM agent_reviews r LEFT JOIN cards c ON c.id=r.card_id
            LEFT JOIN daily_notes n ON n.id=r.daily_note_id
            LEFT JOIN consultation_notes t ON t.id=r.consultation_note_id AND t.booking_id IS NOT NULL
            WHERE r.dispatch_id=:id ORDER BY r.child_id,r.kind,r.id
        """, reads=('agent_reviews.payload', 'cards.draft', 'note=daily_notes.content', 'consultation=consultation_notes.content')), dict(id=row.id)):
            if r.kind == "daily_note" and target and str(r.child_id) != target:
                step["batch_siblings"] = step.get("batch_siblings", 0) + 1
                continue
            if r.purpose == "human":
                step["escalations"].append(r.payload)
                step["reports"].append(dict(r.payload, needed="human", actor=r.role))
                continue
            draft = r.payload | (r.draft or {})
            draft["purpose"] = r.purpose
            if r.purpose == "daily_note_revision":
                from app.core import users
                from app.modules.daily_notes import notes

                draft["content"] = notes.revision(users.get_user(r.assignee_id), r.id)["content"]
            elif r.note:
                draft["content"] = r.note
            if row.source_id in staff.teachers:
                staff.detail(row.source_id, r.kind, draft)
            elif r.consultation:
                draft.update(r.consultation)
            _card(conn, step, event, r, draft, r.public_status or r.status)
    step["groups"] = _group(step["cards"])


def _card(conn, step, event, r, draft, status):
    if "summary" in draft:
        draft.setdefault("text", draft["summary"])
    if r.kind == "consult_slots" and r.card_id:
        draft["slots"] = [dict(x) for x in conn.execute(text("""
            SELECT lower(period) AS start,upper(period) AS end,room_id,r.name AS room
            FROM consultation_slots s JOIN rooms r ON r.id=s.room_id WHERE card_id=:id ORDER BY rank
        """), dict(id=r.card_id)).mappings()]
    elif r.kind == "consult_slots":
        draft.setdefault("slots", [])
    if r.kind == "reply_draft":
        draft["evidence"] = [dict(x) for x in conn.execute(pii_text("""
            SELECT chunk_id,quote FROM card_evidence WHERE card_id=:id ORDER BY rank
        """, reads=('card_evidence.quote',)), dict(id=r.card_id)).mappings()] if r.card_id else []
        for k in ("note_evidence", "record_evidence", "care_evidence"):
            draft["evidence"].extend(draft.get(k, []))
    step["cards"].append(dict(event_id=event.id, version=event.version, status=status,
                              kind=r.kind, classroom_id=r.classroom_id, child_id=r.child_id,
                              request_id=r.request_id, draft=draft))


def _legacy(job, event, s, step):
    from app.core import consultation_notes, db, users
    from app.core.constants import CARE_REQUEST_TYPES
    from app.modules.photos import class_photos
    from app.modules.requests import care_read, runner

    teacher = users.get_member(UUID(s.teacher_id))
    if job == "event_check":
        result = _document(event, s, teacher, legacy=True)
        if result:
            step["sources"].append(dict(source_kind=job, **result))
        return result
    if job == "photo":
        # 시드 사진은 탐지까지 끝났다. 기존 처리기와 교사용 날짜별 분류를 그대로 사용한다.
        for pid in s.photo_ids:
            with db.transaction() as conn:
                photo = class_photos.checked(conn, teacher, UUID(pid), teacher=True)
            class_photos.run(photo["id"])
            day = class_photos.day(teacher, UUID(s.classroom_id), photo["taken_on"])
            item = next(p for p in day["items"] if p["id"] == photo["id"])
            step["sources"].append(dict(source_kind=job, source_id=pid, status=item["status"], faces=len(item["faces"])))
        return bool(s.photo_ids)
    if job == "request":
        key = _request(event, s)
        if event.request_types[0] in CARE_REQUEST_TYPES:
            care_read.read_care(key)
        else:
            runner.run_request(key)
    elif job == "daily_note":
        key = _close(s, teacher)
    elif job == "consult_summary":
        key = _consult(job, s, teacher)
        if key:
            consultation_notes.run(key)
    else:
        return False
    if not key:
        return False
    params = dict(id=key)
    with db.transaction() as conn:
        if job == "request":
            req = _classification(conn, key)
            step["classifications"][str(key)] = req
            step["fallbacks"].extend(dict.fromkeys(detail['handoff_reason'] for detail in conn.scalars(event_query("""
                SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id
            """), params) if 'handoff_reason' in detail))
            status = req["status"]
            for r in conn.execute(pii_json("""
                SELECT c.*,c.id AS card_id,q.child_id,q.classroom_id FROM cards c JOIN requests q ON q.id=c.request_id
                WHERE c.request_id=:id ORDER BY c.created_at,c.id
            """, reads=('cards.check_result', 'cards.draft')), params):
                if r.kind == "director_report":
                    step["escalations"].append(r.draft)
                _card(conn, step, event, r, r.draft, r.status)
        elif job == "daily_note":
            status = conn.scalar(text("SELECT draft_status FROM daily_note_inputs WHERE id=:id"), params)
            for r in conn.execute(pii_json("""
                SELECT c.status,c.kind,c.request_id,i.classroom_id,n.child_id,n.content,n.status AS note_status
                FROM daily_note_inputs i JOIN daily_notes n ON n.input_id=i.id
                JOIN cards c ON c.subject_id=i.id AND c.subject_type='daily_note_batch'
                WHERE i.id=:id ORDER BY n.child_id
            """, reads=('daily_notes.content',)), params):
                if s.child_id and str(r.child_id) != s.child_id:
                    step["batch_siblings"] = step.get("batch_siblings", 0) + 1
                    continue
                _card(conn, step, event, r, dict(content=r.content), "sent" if r.note_status == "sent" else r.status)
        else:
            r = conn.execute(pii_json("""
                SELECT n.status,n.content,q.id AS request_id,q.classroom_id,q.child_id,'consult_summary' AS kind
                FROM consultation_notes n JOIN consultation_bookings b ON b.id=n.booking_id
                JOIN requests q ON q.id=b.request_id WHERE n.id=:id
            """, reads=('consultation_notes.content',)), params).one()
            status = r.status
            if r.content:
                _card(conn, step, event, r, r.content, "pending" if status == "draft" else status)
    step["sources"].append(dict(source_kind=job, source_id=key, status=status))
    return True


def _measure(_, event, s, engine, factory, fail_tool):
    from agents import consultations, llm
    from agents.compare.registry import _bind
    from agents.graphs.role_tools import ROUTES, Toolbox
    from app.api.schemas import actions
    from app.core import config, db
    from app.modules.consultations import commands, ports, slots
    from app.modules.documents import public_sources
    from app.modules.orchestration import entry, scope

    legacy = config.settings.agent_design == "legacy"
    if (config.settings.data_backend != "db" or engine.url.host != "127.0.0.1" or engine.url.port in (None, 5432)
            or not engine.url.database.startswith("yccmp_case_") or config.settings.agent_design != os.getenv("AGENT_DESIGN")):
        raise ValueError("측정용 격리 복원 DB 필요")
    start, original = perf_counter(), Toolbox.call
    step = dict(cards=[], calls=[], tools=[], failures=[], holds=[], reports=[], escalations=[], dispatches=[],
                handoffs=[], fallbacks=[], classifications={}, unavailable=[], sources=[])
    clock = s.fixtures.clock(s.now)

    class ClockType(type):
        def __instancecheck__(cls, value):
            return isinstance(value, datetime)

    class SlotClock(clock, metaclass=ClockType):
        pass

    def model(client, system, user):
        calls = []
        meter = factory(client.role, calls)
        try:
            if isinstance(meter, env.Metered):
                client.retry_delays = ()  # 전송 재시도는 공통 RetryWindow에서만 센다.
                meter.timeout = client.timeout
                return meter._call(system, user)
            return json.dumps(meter.json(system, user), ensure_ascii=False)
        finally:
            for call in calls:
                call.setdefault("usage", None)
                call["actor"] = "supervisor" if client.role == "SUPERVISOR" else actor
                call["prompt_tokens"] = (call["usage"] or {}).get("prompt_tokens")
                step["calls"].append(call)
                if call.get("error_class"):
                    step["failures"].append(call["error_class"])

    def track(role, name, args, invoke):
        at = perf_counter()
        log = dict(actor=role, tool=name, args=args, status="ok", step=len(step["tools"]) + 1)
        step["tools"].append(log)
        try:
            if name == fail_tool:
                raise RuntimeError("주입 장애")
            return invoke()
        except Exception as exc:
            log.update(status="error", error_class=type(exc).__name__)
            step["failures"].append(type(exc).__name__)
            raise
        finally:
            log["seconds"] = round(perf_counter() - at, 6)

    with ExitStack() as stack:
        def inject(obj, key, value):
            stack.enter_context(patch.object(obj, key, value))
        inject(db, "get_engine", lambda: engine)
        inject(llm.OpenAIModel, "_call", model)
        if legacy:
            from app.core import consultation_notes
            from app.modules.daily_notes import runner
            from app.modules.daily_notes.note_toolbox import NoteToolbox
            from app.modules.documents import ingest, reply_service
            from app.modules.documents.tools import RequestToolbox
            from app.modules.photos import class_photos
            from app.modules.requests import agent_stub

            for cls in (NoteToolbox, RequestToolbox):
                def tool(box, name, args, call=cls.call):
                    return track(actor, name, args, lambda: call(box, name, args))
                inject(cls, "call", tool)
            for module, attr, name in (
                (reply_service, "legacy_answer", "draft_answer"), (agent_stub, "propose_slots", "consult_slots"),
                (consultation_notes, "analyze", "summarize_consultation"), (runner, "run_daily_note_drafts", "draft_daily_notes"),
                (class_photos, "day", "photo_results"), (ingest, "run_ingest", "run_ingest"),
            ):
                def invoke(*args, call=getattr(module, attr), label=name, **kwargs):
                    return track(actor, label, {}, lambda: call(*args, **kwargs))
                inject(module, attr, invoke)
        else:
            staff = _Staff()

            def tool(box, name, args):
                value = track(ROUTES[box.item.work_type], name, args, lambda: original(box, name, args))
                if name == "consult_slots" and box.incident.source_kind == "staff_instruction":
                    # 검토표에는 시작 시각과 방 이름만 남는다. 같은 배정이 조회한 종료 시각을 보존한다.
                    staff.slots[str(box.incident.source_id)] = [
                        {k: row[k] for k in ("start", "end", "room_id", "room")} for row in box.candidates
                    ]
                return value
            inject(Toolbox, "call", tool)
        inject(public_sources, "fetch_forecast", s.fixtures.forecast)
        inject(public_sources, "fetch_law", s.fixtures.law_article)
        inject(consultations, "transcribe", lambda *a, **kw: s.transcript)
        # 업무 시각만 고정한다. 선점 만료는 DB clock_timestamp와 같은 실제 시계다.
        for module in (scope, actions, slots, ports):
            inject(module, "datetime", clock)
        inject(commands, "datetime", SlotClock)
        inject(entry, "owner_ports", _bind(entry.owner_ports, datetime=clock))
        with db.transaction() as conn:
            before = conn.scalars(text("SELECT id FROM agent_dispatch")).all()
        jobs = (["request"] if event.request_types else []) + list(event.triggers)
        for job in jobs or ["staff_instruction"]:
            actor = ROUTES[event.request_types[0]] if job == "request" else ROUTES.get(job)
            try:
                if not (_legacy(job, event, s, step) if legacy else _submit(job, event, s, staff)):
                    step["unavailable"].append(job)
            except Exception as exc:
                step["failures"].append(type(exc).__name__)
                step["error"] = job
        if legacy:
            from agents.compare.supervisor import _group
            step["groups"] = _group(step["cards"])
            with db.transaction() as conn:
                if set(conn.scalars(text("SELECT id FROM agent_dispatch"))) != set(before):
                    raise RuntimeError("legacy 사건에 A 배정 발생")
        else:
            with db.transaction() as conn:
                _read(conn, step, event, before, s.child_id, staff)
                step["fallbacks"] = [detail['handoff_reason'] for detail in conn.scalars(event_query("""
                    SELECT jsonb_build_object('detail',e.detail,'secure_detail',e.secure_detail) AS detail FROM events e JOIN agent_dispatch d
                    ON d.id::text=e.detail->>'dispatch_id' WHERE d.id<>ALL(CAST(:old AS uuid[]))
                """), dict(old=before)) if 'handoff_reason' in detail]
            # 자유 지시는 접수 때 담당을 모른다. 04가 고른 담당이 하나면 그 이름으로 센다.
            roles = {d["actor"] for d in step["dispatches"]}
            chosen = next(iter(roles)) if len(roles) == 1 else "staff_instruction"
            for call in step["calls"]:
                call["actor"] = call["actor"] or chosen
        # 사람 선택 전 보호자 GET 대화에 보이는 에이전트 글만 같은 기준으로 센다.
        from app.core import users
        from app.modules.requests import requests

        for key, request in step["classifications"].items():
            guardian = users.get_user(UUID(s.guardian_id))
            request["auto_messages"] = sum(message["sender_type"] == "agent"
                                           for message in requests.detail(guardian, UUID(key))["messages"])
        step["auto_messages"] = sum(r["auto_messages"] for r in step["classifications"].values())
    step.update(seconds=round(perf_counter()-start, 6), failure_count=len(step["failures"]), fallback_count=len(step["fallbacks"]))
    return json.loads(json.dumps(step, default=str))


if __name__ == "__main__":
    env.CONTAINER = os.environ["YCCMP_REAL_CONTAINER"]
    if not env.CONTAINER.startswith(CONTAINER_PREFIXES) or not env._container():
        raise ValueError("[TEST] 측정 전용 컨테이너 필요")
    designs.extra_backends = ("real",)  # 등록된 진입점에서만 허용해 시험판으로 잘못 실행하지 않는다.
    with patch.object(run, "load_designs", designs):
        raise SystemExit(run.main())
