"""T32 영민 그래프 또는 대역을 실행한다. T29에 Celery 워커로 이동.

queued를 한 실행만 가져간다. writer는 트랜잭션 밖에서 호출하고 아이별 결과는 한 번에 저장한다.
입력 행의 xmin으로 이전 실행의 늦은 저장을 막고, 0003의 아이별 이력을 함께 남긴다.
"""

from app.modules.memories.records import draft_run, observed_model
import json
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, time, timedelta
from importlib import import_module
from threading import Thread
from time import monotonic
from typing import get_args
from uuid import UUID, uuid4

from sqlalchemy import text

from agents.graphs.daily_note import closed_day_guard, common_lines
from app.api.schemas.actions import NoteContent
from app.api.schemas.views import OpenCheck
from app.core import scope, users
from app.core.config import settings
from app.core.care import care_view as from_history, sync_request_note
from app.core.constants import NOTE_REQUEST_TYPES
from app.core.db import transaction
from app.core.note_activities import activity_evidence
from app.core.schedule import KST, next_school_day
from app.modules.cards import commands as card_commands
from app.modules.daily_notes import audit, menu_allergy, review
from app.modules.documents.ports import note_menu
from app.modules.daily_notes.care_service import close_inputs
from app.modules.daily_notes.events import edited_child_ids, record, run_state
from app.modules.daily_notes.note_toolbox import NoteToolbox
from app.modules.daily_notes.stub_writer import failed_child
from app.modules.daily_records.records import with_record_memos
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode
from app.modules.orchestration.recovery import AUTO_RETRY_LIMIT
from app.modules.requests import ports as requests_port

log = logging.getLogger(__name__)


class Superseded(Exception):
    """다시 만들기에 밀린 실행. 그래프의 ModelError 재시도 대상이 아니다."""


class _CurrentRunModel:
    def __init__(self, model, input_id, run_token):
        self.model, self.input_id, self.run_token = model, input_id, run_token

    def scoped(self, about):
        return _CurrentRunModel(self.model.scoped(about), self.input_id, self.run_token)

    def _check(self):
        with transaction() as connection:
            current = connection.scalar(text("SELECT xmin::text FROM daily_note_inputs WHERE id=:id"),
                                        {"id": self.input_id})
        if current != self.run_token:
            raise Superseded()

    def json(self, system, user):
        self._check()
        return self.model.json(system, user)

    def observed(self, masked):
        """가림 모델(daily_note._ChildModel)이 호출한다. 기록은 가림 모델 바깥에서 감싼다."""
        record = observed_model(masked, "daily_note", "checker" if getattr(self.model, "role", "") == "CHECKER" else "writer")
        check = self._check

        class Checked:
            def json(self, system, user):
                check()
                return record.json(system, user)

        return Checked()


def target_child_ids(connection, entry, *, exclude_protected=False):
    """작업 당시 명단 기준 아이 ID만 반환한다. 기록에는 본문을 저장하지 않는다."""
    ids = set(connection.scalars(text("""
        SELECT id::text FROM children WHERE org_id=:org AND classroom_id=:class
    """), {"org": entry["org_id"], "class": entry["classroom_id"]}))
    if exclude_protected:
        ids -= set(connection.scalars(text("""
            SELECT child_id::text FROM daily_notes WHERE input_id=:id AND status IN ('ready','sent')
        """), {"id": entry["id"]}))
        ids -= edited_child_ids(connection, entry["id"])
    return sorted(ids)


def care_requests(connection, target, day):
    rows = requests_port.care_requests(connection, target.org_id, target, day)
    if not rows:
        return []
    guardians = set(connection.execute(text("""
        SELECT child_id,user_id FROM child_guardians WHERE org_id=:org AND child_id=ANY(:ids)
    """), dict(org=target.org_id, ids=[r["child_id"] for r in rows])))
    return [r for r in rows
            if (r["child_id"], r["requester_id"]) in guardians]


def _legacy_materials(connection, entry, values):
    start = datetime.combine(entry["note_date"], time.min, KST)
    # 구조화 입력은 requests.care_detail, 확인·완료·취소·거절은 요청 이력에서 읽어요.
    requests = connection.execute(text("""
        SELECT r.id AS request_id, r.id, r.org_id, r.child_id, r.type, r.body AS text, r.care_detail
        FROM requests r
        WHERE r.org_id=:org AND r.classroom_id=:class AND r.type=ANY(CAST(:types AS text[]))
          AND r.created_at>=:start AND r.created_at<:end
          AND EXISTS (SELECT 1 FROM child_guardians g
                      WHERE (g.child_id,g.org_id,g.user_id)=(r.child_id,r.org_id,r.requester_id))
        ORDER BY r.created_at, r.id
    """), {**values, "types": list(NOTE_REQUEST_TYPES), "start": start, "end": start + timedelta(days=1)}).mappings().all()
    return requests


def _payload(connection, entry):
    from app.modules.memories.memories import load_tones
    from app.modules.requests.care import view as care_view
    values = {"org": entry["org_id"], "class": entry["classroom_id"], "date": entry["note_date"]}
    target = entry.get("target")
    if target:
        from app.core.users import get_user
        room = scope.classroom_in_scope(get_user(target.teacher_id, connection), target.classroom_id, connection=connection)
        classroom = {"id": room["id"], "name": room["name"], "age_group": room.get("age_group")}
    else:
        classroom = connection.execute(text("SELECT id, name, age_group FROM classrooms WHERE id=:class AND org_id=:org"),
                                       values).mappings().one()
    roster_ids = target_child_ids(connection, entry)
    children = connection.execute(text("""
        SELECT id, display_name FROM children WHERE org_id=:org AND classroom_id=:class
          AND id::text=ANY(:ids) ORDER BY created_at,id
    """), {**values, "ids": roster_ids}).mappings().all()
    if target:
        requests = [dict(r, org_id=target.org_id, request_id=r["id"], text=r["body"])
                    for r in care_requests(connection, target, entry["note_date"])]
    else:
        requests = _legacy_materials(connection, entry, values)
    menu = note_menu(connection, entry["org_id"], entry["classroom_id"], entry["note_date"])
    memos = {m["child_id"]: m["memo"] for m in entry["child_memos"]}
    memos = with_record_memos(connection, entry, memos)
    # 작성 대상 밖의 아이도 메모에 등장한다. 이 명부는 모델 사본의 이름 가림에만 쓰고, 다른 아이 언급 검사는 반 명부 그대로다.
    names = connection.scalars(text("SELECT DISTINCT display_name FROM children WHERE org_id=:org"), values).all()
    from app.modules.documents import ports as documents
    closed = documents.closed_spans(connection, entry["org_id"])
    following = next_school_day(entry["note_date"], closed)
    payload = {"input_id": entry["id"], "note_date": entry["note_date"], "next_school_day": following,
            "closed_spans": closed, "classroom": dict(classroom),
            "memories": load_tones(connection, entry["org_id"], entry["author_id"], prompt_limits=bool(target)),
            "activities": entry["activities"], "supplies": entry["supplies"],
            "activity_items": activity_evidence(entry.get("activity_items", [])),
            "roster_names": [c["display_name"] for c in children], "mask_names": names,
            "children": [{"child_id": c["id"], "display_name": c["display_name"],
                          "memo": memos.get(str(c["id"]), ""),
                          "requests": [{**{k: r[k] for k in ("request_id", "type", "text")},
                                        "result_line": care["result_line"], "care": care}
                                       for r in requests if r["child_id"] == c["id"]
                                       for care in (from_history(r["care_history"], r["type"], r["care_detail"])
                                                    if target else care_view(connection, r),)]} for c in children
                         if not target or not target.child_id or target.child_id == c["id"]],
            "menu": dict(menu) if menu is not None else None}
    if target:
        if payload["activity_items"]:
            payload["activity_items"] = [i for i in payload["activity_items"] if i["confirmed"] and i["text"].strip()]
            payload["activities"] = "\n".join(i["text"] for i in payload["activity_items"])
        payload["activities"] = (payload["activities"] or "").strip()
        payload["supplies"] = payload["supplies"] or ""
    return json.loads(json.dumps(payload, default=str))


def _validated(result, payload):
    if not isinstance(result, list):
        raise ValueError("writer 결과는 목록이어야 한다")
    by_child = {}
    expected = {child["child_id"] for child in payload["children"]}
    for row in result:
        child_id = str(UUID(str(row["child_id"])))
        if child_id not in expected:
            raise ValueError("입력에 없는 아이")
        by_child.setdefault(child_id, []).append(row)
    rows = []
    for child in payload["children"]:
        try:
            candidates = by_child.get(child["child_id"], [])
            if len(candidates) != 1:
                raise ValueError("아이 결과 누락 또는 중복")
            row = candidates[0]
            content = NoteContent.model_validate(row["content"])
            checks = []
            for check in row["open_checks"]:
                if (isinstance(check, dict) and isinstance(check.get("kind"), str)
                        and check["kind"] not in get_args(OpenCheck.model_fields["kind"].annotation)):
                    # 모르는 행동 종류는 일반 확인(sensitive: 빼기·직접 고치기·그대로 보내기) 버튼으로 두고 problem·action은 살린다
                    log.warning("알림장 확인 종류 미지원 kind=%s → sensitive", check["kind"])
                    check = {**check, "kind": "sensitive"}
                checks.append(OpenCheck.model_validate(check).model_dump(mode="json"))
            if len({c["id"] for c in checks}) != len(checks):
                raise ValueError("확인 ID 중복")
            request_ids = {str(r["request_id"]) for r in child["requests"]}
            for line in content.items:
                if line.source.type == "request" and str(line.source.request_id) not in request_ids:
                    raise ValueError("다른 아이의 요청 출처")
                if line.source.type == "document" and (payload["menu"] is None or
                        str(line.source.document_id) != str(payload["menu"]["document_id"])):
                    raise ValueError("입력에 없는 문서 출처")
            if any(c["request_id"] is not None and c["request_id"] not in request_ids for c in checks):
                raise ValueError("다른 아이의 요청 확인")
            # 출처·형식 검사를 모두 통과한 뒤 메모 없는 아이에게 덧붙인 줄만 뺀다.
            if not child["memo"].strip():
                content.items = [line for line in content.items if line.key != "child"]
            rows.append({"child_id": child["child_id"], "content": content.model_dump(mode="json", exclude_none=True),
                         "open_checks": checks})
        except (ValueError, KeyError, TypeError):
            rows.append(failed_child(payload, child))
    return rows


def batch_event(connection, input_id, action, actor_type, *, actor_id=None, **detail):
    """반 묶음 카드에 incident 이력을 남긴다. 칸 이름은 Auto-Healing incident 기록을 따르고 메모 원문은 넣지 않는다."""
    connection.execute(text("""
        INSERT INTO events (org_id, card_id, actor_type, actor_id, action, detail)
        SELECT org_id, id, :actor_type, :actor, :action, CAST(:detail AS jsonb) FROM cards
        WHERE subject_type='daily_note_batch' AND subject_id=:id
    """), {"id": input_id, "actor_type": actor_type, "actor": actor_id, "action": action,
           "detail": json.dumps({"incident_id": str(input_id), **detail})})


def incident_state(connection, input_id):
    """(자동 재시도 횟수, 첫 실패 뒤 큐 대기를 뺀 ms). 현재 실행 대기는 호출자가 뺀다."""
    return connection.execute(text("""
        WITH history AS (
            SELECT e.* FROM events e JOIN cards c ON (c.id,c.org_id)=(e.card_id,e.org_id)
            WHERE c.subject_type='daily_note_batch' AND c.subject_id=:id
        ), failure AS (
            SELECT min(created_at) AS at FROM history
            WHERE action='tool_failed' OR (action='drafted' AND (detail->>'draft_failed')::int>0)
        )
        SELECT count(*) FILTER (WHERE action='agent_requeued' AND actor_type='system'),
               ((extract(epoch FROM clock_timestamp()-(SELECT at FROM failure))*1000)::bigint
                 - coalesce(sum((detail->>'queue_wait_ms')::bigint)
                     FILTER (WHERE created_at>(SELECT at FROM failure) AND action IN ('drafted','tool_failed')),0))::bigint
        FROM history
    """), {"id": input_id}).one()


def auto_retry_count(connection, input_id):
    """교사의 마지막 다시 만들기 이후 시스템 재등록만 센다."""
    return connection.scalar(text("""
        WITH history AS (
            SELECT e.id,e.actor_type,e.action FROM events e JOIN cards c ON (c.id,c.org_id)=(e.card_id,e.org_id)
            WHERE c.subject_type='daily_note_batch' AND c.subject_id=:id
        )
        SELECT count(*) FROM history WHERE action='agent_requeued' AND actor_type='system'
          AND id>coalesce((SELECT max(id) FROM history WHERE action='agent_requeued'
            AND actor_type='user'),0)
    """), {"id": input_id})


def requeued(connection, input_id, actor_type, actor_id=None):
    trigger = "teacher_regenerate" if actor_type == "user" else "auto_retry"
    if not review.active(connection, input_id):
        card_commands.requeue_legacy_note_batch(connection, input_id, trigger)
    detail = dict(selected_strategy="retry_by_teacher" if actor_type == "user" else "requeue_stale",
                  trigger=trigger, retry_count=incident_state(connection, input_id)[0] + int(actor_type == "system"))
    if actor_type == "system":
        detail["target_child_ids"] = target_child_ids(
            connection, _input_row(connection, input_id), exclude_protected=True)
    batch_event(connection, input_id, "agent_requeued", actor_type, actor_id=actor_id, **detail)


def _input_row(connection, input_id):
    return connection.execute(text("SELECT id,org_id,classroom_id FROM daily_note_inputs WHERE id=:id"),
                              {"id": input_id}).mappings().one()


def queue_failed(input_id):
    with transaction() as connection:
        failed = connection.execute(text("""
            UPDATE daily_note_inputs SET draft_status='failed' WHERE id=:id AND draft_status='queued' RETURNING *
        """), {"id": input_id}).mappings().one_or_none()
        if failed is not None:
            if review.active(connection, input_id):
                trigger = run_state(connection, input_id).get("draft_trigger", "initial")
                review.failed(connection, failed, "알림장 작업 전달 실패")
            else:
                trigger = review.batch(connection, input_id)["draft"].get("draft_trigger", "initial")
            batch_event(connection, input_id, "tool_failed", "system", detected_failure="queue_error",
                        retry_count=incident_state(connection, input_id)[0], detection_ms=0, fallback_used=False,
                        trigger=trigger, queue_wait_ms=0, validation_result="job_failed",
                        recovery_status="pending" if trigger == "initial" else "handed_off",
                        target_child_ids=target_child_ids(connection, failed, exclude_protected=True))


def requeue_daily_note_drafts(*, stale_only=False):
    """API 단독 실행은 시작 때 복구하고, worker 모드는 제한을 넘긴 실행만 복구해요."""
    with transaction() as connection:
        stale = connection.execute(text("""
            SELECT i.id FROM daily_note_inputs i WHERE draft_status='running'
              AND (NOT :stale_only OR coalesce((
                SELECT max(e.created_at) FROM events e WHERE e.org_id=i.org_id AND e.action='tool_called'
                  AND e.card_id IS NOT NULL AND e.detail->>'incident_id'=i.id::text
              ), (
                SELECT (c.draft->>'draft_started_at')::timestamptz FROM cards c
                WHERE c.subject_type='daily_note_batch' AND c.subject_id=i.id AND c.org_id=i.org_id
              ), i.created_at) < now()-make_interval(secs=>:timeout))
            ORDER BY i.id FOR UPDATE OF i SKIP LOCKED
        """), {"stale_only": stale_only, "timeout": settings.daily_note_writer_timeout + 60}).scalars().all()
        for input_id in stale:
            if auto_retry_count(connection, input_id) >= AUTO_RETRY_LIMIT:
                failed = connection.execute(text("""
                    UPDATE daily_note_inputs SET draft_status='failed' WHERE id=:id RETURNING *
                """), {"id": input_id}).mappings().one()
                if review.active(connection, input_id):
                    trigger = run_state(connection, input_id).get("draft_trigger", "auto_retry")
                    review.failed(connection, failed, "알림장 자동 재시도 한도 초과")
                else:
                    trigger = review.batch(connection, input_id)["draft"].get("draft_trigger", "auto_retry")
                batch_event(connection, input_id, "tool_failed", "system",
                            detected_failure="retry_exhausted", retry_count=AUTO_RETRY_LIMIT,
                            trigger=trigger, validation_result="retry_exhausted",
                            detection_ms=0, fallback_used=False, queue_wait_ms=0,
                            recovery_status="handed_off",
                            target_child_ids=target_child_ids(connection, failed, exclude_protected=True))
            else:
                connection.execute(text("""
                    UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id
                """), {"id": input_id})
                requeued(connection, input_id, "system")
        return connection.scalars(text("""
            SELECT id FROM daily_note_inputs WHERE draft_status='queued' ORDER BY created_at, id
        """)).all()


def _write(payload, run_token, *, toolbox_for):
    # 시간 초과 뒤 도착한 결과는 버린다. writer에는 DB 저장 책임이 없다.
    # 단 시간 안에 끝난 아이 것은 남긴다: 못 끝난 아이는 _validated가 아이별 실패(직접 쓰기·다시 만들기)로 채운다.
    future = Future()
    done = []

    def invoke():
        try:
            path = ("agents.graphs.daily_note:draft_daily_notes" if settings.daily_note_writer == "graph"
                    else settings.daily_note_writer)
            module, name = path.split(":", 1)
            write = getattr(import_module(module), name)
            if settings.daily_note_writer == "graph":
                from agents.ask import Door

                future.set_result(write(payload,
                                        writer=_CurrentRunModel(Door("알림장 쓰기"), payload["input_id"], run_token),
                                        checker=_CurrentRunModel(Door("알림장 검사"), payload["input_id"], run_token),
                                        toolbox_for=toolbox_for, done=done))
            else:
                future.set_result(write(payload))
        except BaseException as error:
            future.set_exception(error)

    from agents.llm import keep_trace
    Thread(target=keep_trace(invoke), name="daily-note-writer", daemon=True).start()
    try:
        return future.result(timeout=settings.daily_note_writer_timeout)
    except TimeoutError:
        finished = list(done)  # 시간 초과 순간의 사본. 이후 도착분은 쓰지 않는다
        if not finished:
            raise
        log.warning("알림장 초안 시간 초과 input_id=%s 끝난 아이 %d명만 저장", payload["input_id"], len(finished))
        return finished


def _supplies_text(prepared, payload):
    """준비물 원문 줄마다 AI를 한 번 불러 {원문: 다듬은 글} 표를 만든다. 트랜잭션 밖에서 부른다.

    표의 값이 None이면 통신문에 챙길 것이 없어 줄을 만들지 않는다. 표에 없는 원문은 그대로 저장한다.
    다듬지 못한 통신문 줄은 따로 돌려줘 선생님 확인을 붙인다. 선생님 줄은 원문 그대로가 곧 안전한 값이다.
    """
    from agents import supplies
    from agents.ask import About

    names = payload.get("mask_names") or ()
    room = payload["classroom"].get("name")
    about = About(names, () if room in names else (room,))
    table, unpolished = {}, set()
    for line in prepared:
        kind, value = line["source"]["type"], line["value"]
        if value in table or value in unpolished:
            continue
        try:
            table[value] = supplies.polish(kind, value, about)
        except Exception as error:  # noqa: BLE001 - 모델·답 모양·숫자 검사 실패는 모두 원문으로 돌린다
            log.warning("준비물 다듬기 실패 kind=%s error_type=%s", kind, type(error).__name__)
            if kind == "document":
                unpolished.add(value)
    return table, unpolished


def _polished(prepared, polished):
    """저장 직전 줄에 다듬은 글을 넣는다. 원문이 그사이 바뀌어 표에 없으면 원문 그대로 둔다."""
    table, unpolished = polished
    lines, checks = [], []
    for line in prepared:
        value = line["value"]
        if value in table:
            if table[value] is None:
                continue
            line = dict(line, value=table[value])
        elif value in unpolished:
            checks.append(dict(id=str(uuid4()), item_key="supplies", kind="check_failed",
                               problem="준비물을 다듬지 못해 통신문 원문을 그대로 넣었어요.",
                               action="보호자가 챙길 것만 남았는지 직접 읽고 확인해 주세요.", sentence=value, request_id=None))
        lines.append(line)
    return lines, checks


@draft_run("daily_note", "daily_note_input")
def run_daily_note_drafts(input_id):
    with transaction() as connection:
        entry = connection.execute(text("""
            UPDATE daily_note_inputs SET draft_status='running' WHERE id=:id AND draft_status='queued'
            RETURNING *, xmin::text AS run_token
        """), {"id": input_id}).mappings().one_or_none()
        if entry is None:
            return
        is_a = review.active(connection, input_id)
        if is_a:
            metadata = run_state(connection, input_id)
            wait = datetime.now(KST) - metadata.get("draft_queued_at", entry["created_at"])
            metadata["queue_wait_ms"] = max(0, round(wait.total_seconds() * 1000))
            batch_event(connection, input_id, "tool_called", "agent", tool="draft_daily_notes")
        else:
            metadata = card_commands.start_legacy_note_batch(connection, entry["org_id"], input_id, entry["created_at"])
        retry_count, started = incident_state(connection, input_id)[0], monotonic()
    trigger, queue_wait_ms = metadata.get("draft_trigger", "initial"), metadata["queue_wait_ms"]
    try:
        with transaction() as connection:
            target = hold = inputs = prepared = None
            version = metadata.get("input_version", 1)
            if is_a:
                event, _ = review.enqueue(connection, entry, version)
                target = event.scope
                entry = dict(entry, target=target)
            payload = audit.Batch(_payload(connection, entry), entry["org_id"])
            if is_a:
                inputs = close_inputs(payload)
                if any(inputs):
                    prepared, hold = review.supplies_lines(connection, target, entry["note_date"], entry["supplies"])
                    payload["supplies"] = "\n\n".join(line["value"] for line in prepared)
            confirmed = set(connection.scalars(text("""
                SELECT child_id::text FROM daily_notes WHERE input_id=:id AND status IN ('ready','sent')
            """), {"id": input_id}))
            protected = confirmed | edited_child_ids(connection, input_id)
            payload["children"] = [c for c in payload["children"] if c["child_id"] not in protected]
            allergy_input = menu_allergy.snapshot(connection, entry, [c["child_id"] for c in payload["children"]])
        allergy_answers = menu_allergy.compare(allergy_input)

        def toolbox_for(child):
            if not child["memo"].strip():
                return None
            return NoteToolbox(entry["org_id"], entry["classroom_id"], child["child_id"], entry["note_date"],
                               activity_items=entry["activity_items"],
                               target=replace(target, child_id=UUID(child["child_id"])) if target else None)

        rows, polished = [], ({}, set())
        if payload["children"] and (not is_a or any(inputs)):
            from agents.llm import keep_trace

            # 준비물은 반 공통 줄이라 아이마다가 아니라 원문 줄마다 한 번, 알림장 쓰기와 나란히 부른다.
            with ThreadPoolExecutor(1, thread_name_prefix="daily-note-supplies") as pool:
                pending = (pool.submit(keep_trace(_supplies_text), prepared, payload)
                           if prepared and settings.daily_note_writer == "graph" else None)
                rows = _validated(_write(payload, entry["run_token"], toolbox_for=toolbox_for), payload)
                polished = pending.result() if pending else polished
        with transaction() as connection:
            current = connection.execute(text("SELECT xmin::text FROM daily_note_inputs WHERE id=:id FOR UPDATE"),
                                         {"id": input_id}).scalar_one_or_none()
            if current != entry["run_token"]:
                return
            if is_a:
                # 마지막 자료 조회부터 저장까지 관찰 삭제가 끼어들지 않게 한다.
                connection.execute(text("""
                    SELECT id FROM daily_records WHERE org_id=:org AND classroom_id=:room AND note_date=:day
                      AND deleted_at IS NULL ORDER BY id FOR SHARE
                """), dict(org=entry["org_id"], room=entry["classroom_id"], day=entry["note_date"]))
            latest = _payload(connection, entry)
            counts = {"saved": 0, "needs_check": 0, "draft_failed": 0}
            if is_a and any(inputs):
                inputs = close_inputs(latest)
                if not hold and any(inputs):
                    fresh, hold = review.supplies_lines(connection, target, entry["note_date"], entry["supplies"], lock=True)
                    if prepared and not fresh and not hold:
                        hold = Hold(HoldCode.ANSWER_GAP, "준비물 원문을 다시 확인해 주세요.")
                    prepared = fresh

            def apply():
                current_allergy = menu_allergy.snapshot(connection, entry, [r["child_id"] for r in rows])
                allergy = menu_allergy.checks(allergy_input, allergy_answers, current_allergy)
                _save_rows(connection, entry, payload, latest, rows, counts, metadata, trigger, hold, allergy, prepared, polished)

            if is_a:
                reason = review.NoteReview(connection, entry, apply, hold).finish(version, inputs)
                if reason:
                    connection.execute(text("UPDATE daily_note_inputs SET draft_status='failed' WHERE id=:id"), {"id": input_id})
                    batch_event(connection, input_id, "held", "agent", failure_reason=reason)
                    return
            else:
                apply()
            connection.execute(text("UPDATE daily_note_inputs SET draft_status='succeeded' WHERE id=:id"), {"id": input_id})
            # 대체 응답 = 아이별 초안이 실패해 반 공통 줄 템플릿과 draft_failed 확인으로 저장된 아이가 있음.
            passed, failed_ms = counts["saved"] - counts["draft_failed"], incident_state(connection, input_id)[1]
            outcome = {"fallback_used": counts["draft_failed"] > 0, "validation_result": (
                "all_children_passed" if not counts["draft_failed"] else
                "some_children_template" if passed else "all_children_template")}
            if is_a:
                review.update_batch(connection, review.batch(connection, input_id), validation_result=outcome["validation_result"])
            else:
                card_commands.merge_legacy_note_batch(connection, input_id, {"validation_result": outcome["validation_result"]})
            if failed_ms is not None:
                outcome["recovery_status"] = ("recovered" if not counts["draft_failed"] else
                                              "fallback" if passed else "handed_off")
                outcome["duration_ms"] = max(0, failed_ms - queue_wait_ms) if passed else None
            elif counts["draft_failed"] and not passed:
                outcome["recovery_status"] = "handed_off"
            batch_event(connection, input_id, "drafted", "agent", retry_count=retry_count,
                        trigger=trigger, queue_wait_ms=queue_wait_ms, detection_ms=round((monotonic()-started)*1000),
                        **({} if payload.peak is None else {"peak_active_writers": payload.peak}), **counts, **outcome)
    except Superseded:
        return
    except Exception as error:
        # 예외 원문에는 입력 메모가 섞일 수 있어 종류만 기록하고 API에는 고정 오류를 준다.
        log.error("알림장 초안 실패 input_id=%s error_type=%s", input_id, type(error).__name__)
        with transaction() as connection:
            failed = connection.execute(text("""
                UPDATE daily_note_inputs SET draft_status='failed' WHERE id=:id AND xmin::text=:token RETURNING id
            """), {"id": input_id, "token": entry["run_token"]}).one_or_none()
            # 다시 만들기에 밀린 옛 실행의 실패는 남기지 않는다.
            if failed is not None:
                if is_a:
                    try:
                        with connection.begin_nested():
                            review.failed(connection, entry, "알림장 작성 실패")
                    except Exception as failure:
                        log.error("알림장 보류 저장 실패 input_id=%s error_type=%s", input_id, type(failure).__name__)
                batch_event(connection, input_id, "tool_failed", "system", retry_count=retry_count,
                            trigger=trigger, queue_wait_ms=queue_wait_ms,
                            detected_failure="writer_timeout" if isinstance(error, TimeoutError) else "writer_error",
                            detection_ms=round((monotonic() - started) * 1000), fallback_used=False,
                            validation_result="job_failed", recovery_status="pending" if trigger == "initial" else "handed_off",
                            target_child_ids=target_child_ids(connection, _input_row(connection, input_id),
                                                              exclude_protected=True))


def _put_meal(items, meal):
    """식사 줄을 그날 장부의 것 하나로 바꾼다. 다른 줄의 차례는 그대로 둔다."""
    at = next((i for i, line in enumerate(items) if line["key"] == "meal"),
              sum(line["key"] in ("day", "supplies") for line in items))
    items[:] = [line for line in items if line["key"] != "meal"]
    if meal:
        items.insert(at, meal)


def _save_rows(connection, entry, payload, latest, rows, counts, metadata, trigger, hold, allergy_checks,
               prepared=None, polished=None):
    input_id = entry["id"]
    if not entry.get("target") and entry["supplies"].strip():
        prepared, hold = review.supplies_lines(connection, review.user_scope(
            connection, users.get_user(entry["author_id"], connection), entry["classroom_id"]), entry["note_date"], entry["supplies"])
    edited = edited_child_ids(connection, input_id)
    current_children = {c["child_id"]: c for c in latest["children"]}
    input_children = {c["child_id"]: c for c in payload["children"]}
    for row in rows:
        previous = connection.execute(text("""
            SELECT * FROM daily_notes WHERE input_id=:input AND child_id=:child FOR UPDATE
        """), {"input": input_id, "child": row["child_id"]}).mappings().one_or_none()
        if previous is not None and (previous["status"] in ("ready", "sent") or row["child_id"] in edited):
            continue
        child = input_children[row["child_id"]]
        current = current_children.get(row["child_id"])
        known = {r["request_id"]: r for r in child["requests"]}
        if entry.get("target") and current and child["memo"] != current["memo"]:
            # 지운 관찰이 원본이나 확인 문구에도 남지 않도록 이 아이만 공통 초안으로 돌린다.
            row = failed_child(payload, current)
            known = {}
        # c1 같은 writer 내부 ID는 저장 전에 바꾼다. 아이별 실패 확인에도 같은 규칙을 쓴다.
        checks = [{**check, "id": str(uuid4()), "request_id": check.get("request_id")}
                  for check in row["open_checks"]]
        # 모델이 읽은 뒤 접수·수정·취소된 요청도 최신 줄과 확인으로 맞춘다. AI 원본은 보존한다.
        original = json.dumps(row["content"], default=str)
        for request in current["requests"] if current else ():
            if request != known.get(request["request_id"]):
                row["content"], checks = sync_request_note(row["content"], checks, request)
        if entry.get("target") or entry["supplies"].strip():
            if not prepared and not hold and entry["supplies"].strip() not in review.NO_SUPPLIES:
                prepared, hold = review.supplies_lines(connection, entry.get("target") or review.user_scope(
                    connection, users.get_user(entry["author_id"], connection), entry["classroom_id"]), entry["note_date"], entry["supplies"])
                if not prepared and not hold:
                    hold = Hold(HoldCode.ANSWER_GAP, "준비물 원문을 다시 확인해 주세요.")
            # 작성기가 준비물 문구를 바꾸거나 추가해도 문서와 대조한 반 공통 줄만 허용한다.
            items = row["content"]["items"]
            items[:] = [line for line in items if line["key"] != "supplies"]
            checks = [c for c in checks if c["item_key"] != "supplies"]
            if prepared and not hold:
                lines, failed = _polished(prepared, polished or ({}, set()))
                position = next((i for i, line in enumerate(items) if line["key"] == "meal"), len(items))
                items[position:position] = lines
                checks += failed
                if lines != prepared:
                    # 다듬은 줄도 AI가 쓴 글이라 원본에 같이 남긴다. 선생님이 손대지 않으면 수정량이 0이다.
                    kept = json.loads(original)
                    kept["items"] = [line for line in kept.get("items", []) if line["key"] != "supplies"] + lines
                    original = json.dumps(kept, default=str)
            if hold:
                checks.append(dict(id=str(uuid4()), item_key="supplies", kind="date_check",
                                   problem=hold.reason, sentence=entry["supplies"], request_id=None))
        # 작성 도중 식단을 바꾼 경우에도 저장 직전 장부에서 고른 식사만 내보낸다.
        meal, items = common_lines(latest).get("meal"), row["content"]["items"]
        if [line for line in items if line["key"] == "meal"] != ([meal] if meal else []):
            # 선생님이 고친 게 아니라서 원본도 같이 바꾼다. 그래야 수정량이 0이다.
            kept = json.loads(original)
            for lines in (items, kept.setdefault("items", [])):
                _put_meal(lines, meal)
            original = json.dumps(kept, default=str)
        checks += [allergy_checks[row["child_id"]]] if row["child_id"] in allergy_checks else []
        closed_day_guard(latest, {"content": row["content"], "open_checks": checks})
        if entry.get("target"):
            data = dict(content=row["content"], open_checks=checks, original=original)
            draft = CardDraft("daily_note", "daily_note", data, UUID(row["child_id"]))
            note_id = review.save_note(connection, entry["org_id"], entry["id"], entry["run_token"], draft)
            saved = dict(id=note_id, org_id=entry["org_id"], status="needs_check" if checks else "draft")
        else:
            saved = connection.execute(text("""
                INSERT INTO daily_notes (org_id,input_id,child_id,note_date,status,content,open_checks,ai_original)
                VALUES (:org,:input,:child,:date,:status,CAST(:content AS jsonb),CAST(:checks AS jsonb),CAST(:original AS jsonb))
                ON CONFLICT (child_id, note_date) DO UPDATE SET
                    content=EXCLUDED.content, ai_original=EXCLUDED.ai_original,
                    open_checks=EXCLUDED.open_checks, status=EXCLUDED.status
                WHERE daily_notes.input_id=EXCLUDED.input_id AND daily_notes.status IN ('draft','needs_check')
                RETURNING *
            """), {"org": entry["org_id"], "input": input_id, "child": row["child_id"], "date": entry["note_date"],
                   "status": "needs_check" if checks else "draft",
                   "content": json.dumps(row["content"], default=str), "original": original,
                   "checks": json.dumps(checks, default=str)}).mappings().one()
        counts["saved"] += 1
        counts["needs_check"] += int(saved["status"] == "needs_check")
        counts["draft_failed"] += int(any(c["kind"] == "draft_failed" for c in checks))
        payload.link(connection, row["child_id"], saved["id"])
        audit.regenerated(connection, previous, saved, original, trigger)
        record(connection, saved, "daily_note_drafted",
               from_status=previous["status"] if previous else None,
               draft_failed=any(c["kind"] == "draft_failed" for c in checks), open_check_count=len(checks),
               trigger=trigger,
               **({"regenerated_by": metadata["regenerated_by"]} if metadata.get("regenerated_by") else {}))
