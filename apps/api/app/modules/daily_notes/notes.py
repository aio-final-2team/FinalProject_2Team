"""API 22~26·30. 입력 잠금 → 아이별 잠금 순서를 발송·수정이 함께 쓴다."""

import json
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import text

from agents.graphs.daily_note import source_request_ids
from app.api.schemas.actions import NoteBatchIn, NoteDraftIn
from app.core import config, note_activities, scope
from app.core.config import settings
from app.core.db import transaction
from app.core.photos import profile_view
from app.core.errors import ApiError
from app.core.note_content import corrected_meals, resolved_for_patch, restore_supplies, supplies_changed, validate_content
from app.core.consents import require_complete
from app.core.care import note_content, sync_request_note
from app.core.constants import LATE_NOTE_REQUEST_NOTICE, NOTE_REQUEST_TYPES, notification_title
from app.core.jobs import dispatch
from app.core.note_activities import cover_photo_ids, validate_covers
from app.core.schedule import KST, deliver_after, due_at
from app.modules.cards import commands as card_commands
from app.modules.daily_notes import audit, missing_fields, review
from app.modules.photos import ports as photos_port
from app.modules.daily_notes.events import edited_child_ids, record, run_state
from app.modules.daily_notes.runner import care_requests, requeued
from app.modules.requests import ports as requests_port
from app.modules.notifications.notifications import enqueue

input_in_scope = scope.note_input_in_scope


def suggest_activities(user, classroom_id, body):
    values = {"org": user.org_id, "class": classroom_id, "user": user.id,
              "today": datetime.now(KST).date(), "day": body.note_date, "ids": body.photo_ids}
    with transaction() as connection:
        classroom = connection.execute(text("SELECT * FROM classrooms WHERE id=:class AND org_id=:org"),
                                       values).mappings().one_or_none()
        scope._checked(user, classroom, classroom is not None, "classroom", classroom_id)
        homeroom = connection.scalar(text("""SELECT EXISTS (SELECT 1 FROM classroom_staff
            WHERE org_id=:org AND classroom_id=:class AND user_id=:user AND is_homeroom
              AND (valid_from IS NULL OR valid_from<=:today) AND (valid_to IS NULL OR valid_to>=:today))"""), values)
        note_activities.suggest_access(user.role, homeroom)
        require_complete(user, connection)
        target = review.user_scope(connection, user, classroom_id)
        rows = []
        photos = photos_port.activity_photos(connection, user, target, body.photo_ids, record=rows.extend)
        faces, allowed = note_activities.suggestion_consent(connection, user.org_id, classroom_id, body.photo_ids)
        skipped = note_activities.validate_suggest_photos(body, photos, user.org_id, classroom_id, faces, allowed)
        audit.transfer(rows, {p["id"] for p in photos} - {p.photo_id for p in skipped})
        names = list(connection.scalars(text("SELECT display_name FROM children WHERE org_id=:org"), values))
    result, provider, metrics = audit.suggest(user, classroom_id, body, photos, names, skipped)
    from app.modules.feed.feed import record as record_event
    with transaction() as connection:
        record_event(connection, user, "note_activities_suggested", photo_count=len(photos) - len(skipped),
                     activity_count=len(result.activities), provider=provider, **metrics)
    return result


def reply(user, note_id, body, background_tasks, trace_id, client_request_id=None):
    from app.modules.requests.requests import create

    note = scope.note_in_scope(user, note_id)
    req, _ = create(user, background_tasks=background_tasks, client_request_id=client_request_id or str(uuid4()),
                    type="inquiry", body=body, child_id=note["child_id"], previous_request_id=None,
                    trace_id=trace_id, source_note_id=note_id)
    return {"request_id": req["id"]}


def supplies_check(user, note_id):
    with transaction() as connection:
        scope.note_in_scope(user, note_id, connection=connection)
        note = connection.execute(text("SELECT * FROM daily_notes WHERE id=:id FOR UPDATE"),
                                  {"id": note_id}).mappings().one()
        if not any(line["key"] == "supplies" and line["value"].strip() for line in note["content"]["items"]):
            raise ApiError(409, "INVALID_TRANSITION")
        at = connection.scalar(text("""
            UPDATE daily_notes SET supplies_checked_at=coalesce(supplies_checked_at,clock_timestamp())
            WHERE id=:id RETURNING supplies_checked_at
        """), {"id": note_id})
        return {"supplies_checked_at": at}


def batch_view(connection, input_id, org_id):
    return batch_views(connection, [input_id], org_id).get(input_id)


def batch_views(connection, input_ids, org_id):
    """알림장 묶음마다 초안 상태와 반 아이들. 받은함은 묶음이 여럿이라 한 번에 읽어요."""
    values = {"ids": sorted({str(i) for i in input_ids}), "org": org_id}
    views = {entry["id"]: {"input_id": entry["id"], "draft_status": entry["draft_status"], "children": []}
             for entry in connection.execute(text("""
                 SELECT id,draft_status FROM daily_note_inputs WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))
             """), values).mappings()}
    if views:
        for row in connection.execute(text("""
            SELECT i.id,c.id AS child_id,c.display_name,n.id AS note_id,coalesce(n.status,'missing') AS status
            FROM daily_note_inputs i JOIN children c ON (c.org_id,c.classroom_id)=(i.org_id,i.classroom_id)
            LEFT JOIN daily_notes n ON (n.child_id,n.org_id,n.input_id)=(c.id,c.org_id,i.id)
            WHERE i.org_id=:org AND i.id=ANY(CAST(:ids AS uuid[])) AND c.withdrawn_at IS NULL ORDER BY c.display_name,c.id
        """), values).mappings():
            views[row["id"]]["children"].append({k: row[k] for k in ("child_id", "display_name", "note_id", "status")})
    return views


def _sync_request(connection, note, req, change="received"):
    from app.modules.requests.care import view as care_view

    content, checks = sync_request_note(note["content"], note["open_checks"],
        {"request_id": str(req["id"]), "type": req["type"], "text": req["body"], "care": care_view(connection, req)},
        remove=change == "rejected", existing_only=change in ("care_updated", "care_message", "completed"), change=change)
    if (content, checks) == (note["content"], note["open_checks"]):
        return
    status = "needs_check" if checks else "draft"
    connection.execute(text("""
        UPDATE daily_notes SET content=CAST(:content AS jsonb),open_checks=CAST(:checks AS jsonb),
            status=:status,confirmed_by=NULL,confirmed_at=NULL WHERE id=:id
    """), {"id": note["id"], "status": status, "content": json.dumps(content), "checks": json.dumps(checks)})
    if note["status"] == "ready" or change != "received":
        record(connection, {**note, "status": status}, "returned", from_status=note["status"],
               request_id=str(req["id"]), care_change=change)


def care_day(req):
    """투약·귀가는 할 날(care_date), 다른 요청은 보낸 날이 그 알림장의 날이에요."""
    return req.get("care_date") or req["created_at"].astimezone(KST).date()


def care_changed(connection, req, change):
    # 첫 초안 INSERT 전에도 입력을 잠가, 저장 직전 요청 조회와 보호자 변경을 직렬화한다.
    day = care_day(req)
    entries = connection.execute(text("""
        SELECT i.id,i.note_date FROM daily_note_inputs i WHERE i.org_id=:org AND (
            (i.classroom_id=:class AND i.note_date=:date) OR EXISTS (
                SELECT 1 FROM daily_notes n WHERE n.input_id=i.id AND n.child_id=:child AND n.status<>'sent'))
        ORDER BY i.id FOR UPDATE
    """), {"org": req["org_id"], "child": req["child_id"], "class": req["classroom_id"], "date": day}).all()
    for entry_id, note_date in entries:
        for note in connection.execute(text("""
            SELECT * FROM daily_notes WHERE input_id=:input AND child_id=:child AND org_id=:org
                AND status<>'sent' FOR UPDATE
        """), {"input": entry_id, "child": req["child_id"], "org": req["org_id"]}).mappings():
            # 투약·귀가 줄은 그 일을 할 날의 알림장에만 있어요. 날짜가 옮겨 가면 다른 날 알림장에서는 빼요.
            _sync_request(connection, note, req, change if note_date == day else "rejected")


def request_received(connection, req, event):
    if req["type"] not in NOTE_REQUEST_TYPES:
        return
    entry = connection.execute(text("""
        SELECT * FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:date FOR UPDATE
    """), {"org": req["org_id"], "class": req["classroom_id"],
           "date": care_day(req)}).mappings().one_or_none()
    if entry is None:
        return
    note = connection.execute(text("""
        SELECT * FROM daily_notes WHERE input_id=:input AND child_id=:child AND org_id=:org FOR UPDATE
    """), {"input": entry["id"], "child": req["child_id"], "org": req["org_id"]}).mappings().one_or_none()
    if note is None:
        return
    if note["status"] != "sent":
        _sync_request(connection, note, req)
    card = connection.execute(text("""
        SELECT * FROM cards WHERE org_id=:org AND subject_type='daily_note_batch' AND subject_id=:id
    """), {"org": req["org_id"], "id": entry["id"]}).mappings().one()
    enqueue(connection, {**event, "card_id": card["id"]}, req, card["assignee_id"], "new_card",
            LATE_NOTE_REQUEST_NOTICE, dedupe_key=f"late_note_request:{req['id']}:{card['id']}", subject_id=note["id"])


def classroom_children(user, classroom_id, *, connection=None, care=False):
    with (transaction() if connection is None else nullcontext(connection)) as connection:
        scope.classroom_in_scope(user, classroom_id, connection=connection)
        items = connection.execute(text("""
            SELECT id, display_name, classroom_id, birth_date, profile_photo_path FROM children
            WHERE org_id=:org AND classroom_id=:class AND withdrawn_at IS NULL ORDER BY display_name, id
        """), {"org": user.org_id, "class": classroom_id}).mappings().all()
        notes = {}
        if care:  # 돌봄 메모는 화면 응답에만 실어요. 알림장을 만드는 길(AI)은 부르지 않아요
            from app.modules.memories.memories import classroom_care_notes
            notes = classroom_care_notes(connection, user.org_id, [row["id"] for row in items])
    return {"items": [{"id": row["id"], "display_name": row["display_name"], "classroom_id": row["classroom_id"],
                       "profile_photo": profile_view(row["id"], row["profile_photo_path"]),
                       "birth_date": row["birth_date"], "care_notes": notes.get(row["id"], [])} for row in items]}


def draft_view(entry):
    error = None
    if entry["draft_status"] == "failed":
        error = {"code": "UPSTREAM_UNAVAILABLE", "message": "모델 응답이 없어 초안을 만들지 못했어요."}
        with transaction() as conn:
            if review.active(conn, entry["id"]):
                reason = run_state(conn, entry["id"]).get("failure_reason")
                if reason:
                    error = {"code": "VALIDATION_FAILED", "message": reason}
    return {"input_id": entry["id"], "draft_status": entry["draft_status"], "error": error}


def draft(user, body: NoteBatchIn, background_tasks, *, closing=False, child_id=None):
    """명시한 마감만 빈 신호·발송 뒤 정정을 받는다. 기존 drafts 재전송은 원래 판을 돌려준다."""
    empty = not isinstance(body, NoteDraftIn)
    if closing and config.settings.agent_design != "a":
        raise ApiError(404, "NOT_FOUND")
    if not isinstance(body, NoteBatchIn) or not closing and (empty or child_id):
        raise ApiError(422, "VALIDATION_FAILED")
    proposed = False
    with transaction() as connection:
        children = classroom_children(user, body.classroom_id, connection=connection)["items"]
        require_complete(user, connection)
        target = review.close_scope(connection, user, body.classroom_id, child_id) if closing else None
        child_ids = {child["id"] for child in children}
        memos, items = ([], []) if empty else (body.child_memos, body.activity_items)
        for memo in memos:
            if memo.child_id not in child_ids:
                raise ApiError(422, "VALIDATION_FAILED", child_id=memo.child_id)
        covers = cover_photo_ids(items)
        values = {"org": user.org_id, "class": body.classroom_id, "date": body.note_date,
                  "activities": None if empty else body.activities, "supplies": "" if empty else body.supplies,
                  "author": user.id, "items": json.dumps([item.model_dump(mode="json") for item in items]),
                  "memos": json.dumps([m.model_dump(mode="json") for m in memos])}
        entry = connection.execute(text("""
            INSERT INTO daily_note_inputs
                (org_id, classroom_id, note_date, activities, supplies, author_id, child_memos, activity_items)
            VALUES (:org, :class, :date, :activities, :supplies, :author, CAST(:memos AS jsonb), CAST(:items AS jsonb))
            ON CONFLICT (classroom_id, note_date) DO NOTHING RETURNING *
        """), values).mappings().one_or_none()
        created = entry is not None
        if not created:
            entry = connection.execute(text("""
                SELECT * FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:date FOR UPDATE
            """), values).mappings().one()
        active = config.settings.agent_design == "a" if created else review.active(connection, entry["id"])
        photos = photos_port.cover_photos(connection, user.org_id, covers, lock=True, processing=not (active or closing))
        validate_covers(covers, photos, user.org_id, body.classroom_id, body.note_date)
        if created and active:
            review.create_batch(connection, dict(entry, child_id=child_id if empty else None))
        elif closing and empty and active:
            received = connection.scalar(text("""
                SELECT EXISTS (SELECT FROM agent_dispatch WHERE org_id=:org AND source_kind='daily_note'
                  AND source_id=:id AND seq IS NULL
                  AND (child_id IS NULL OR child_id IS NOT DISTINCT FROM CAST(:child AS uuid)))
            """), dict(org=user.org_id, id=str(entry["id"]), child=child_id))
            if not received:
                # 다른 아이의 실행을 덮어쓰지 않는다. 진행 중이면 접수를 거절해 재시도를 명시한다.
                if entry["draft_status"] in ("queued", "running"):
                    raise ApiError(409, "INVALID_TRANSITION")
                version = run_state(connection, entry["id"])["input_version"] + 1
                entry = connection.execute(text("""
                    UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id RETURNING *
                """), dict(id=entry["id"])).mappings().one()
                requeued(connection, entry["id"], "user", user.id)
                review.enqueue(connection, dict(entry, child_id=child_id), version)
                created = True
        elif (not created and active and not empty and not entry["activities"] and not entry["activity_items"]
              and entry["draft_status"] in ("failed", "succeeded") and not connection.scalar(text(
                  "SELECT 1 FROM daily_notes WHERE input_id=:id AND status='sent' LIMIT 1"), dict(id=entry["id"]))):
            version = run_state(connection, entry["id"])["input_version"] + 1
            entry = connection.execute(text("""
                UPDATE daily_note_inputs SET activities=:activities, supplies=:supplies, draft_status='queued',
                    child_memos=CAST(:memos AS jsonb), activity_items=CAST(:items AS jsonb)
                WHERE id=:id RETURNING *
            """), dict(values, id=entry["id"])).mappings().one()
            requeued(connection, entry["id"], "user", user.id)
            review.enqueue(connection, entry, version)
            created = True
        elif closing and not created and not empty and entry["draft_status"] == "succeeded":
            proposed = review.propose(connection, target, entry["id"], body)
        elif created:
            card_commands.create_legacy_note_batch(connection, user.org_id, entry["id"], user.id,
                                                   due_at(datetime.now(KST), kind="daily_note"))
    if isinstance(proposed, review.NameQuestion):
        # AI에게 묻는 동안 연결과 잠금을 쥐지 않는다. 다시 들어와 권한·발송판·명부를 처음부터 대조한다.
        proposed.ask()
        with transaction() as connection:
            target = review.close_scope(connection, user, body.classroom_id, child_id)
            connection.execute(text("SELECT id FROM daily_note_inputs WHERE id=:id AND org_id=:org FOR UPDATE"),
                               {"id": entry["id"], "org": user.org_id})
            proposed = review.propose(connection, target, entry["id"], body, cleared=proposed)
    if created:
        dispatch("daily_note", entry["id"], background_tasks)
    return draft_view(entry), created or proposed


def photos_by_note(connection, org_id, notes):
    entries = connection.execute(text("""SELECT id,classroom_id,note_date,activity_items FROM daily_note_inputs
        WHERE org_id=:org AND id=ANY(:ids)"""), {"org": org_id, "ids": list({n["input_id"] for n in notes})}).mappings().all()
    covers = list({item["cover_photo_id"] for entry in entries for item in entry["activity_items"]
                   if item.get("cover_photo_id")})
    photos = photos_port.cover_photos(connection, org_id, covers)
    finished = [p for p in photos if p["status"] != "processing"]
    result = {}
    for entry in entries:
        active = len(finished) != len(photos) and review.active(connection, entry["id"])
        for note in notes:
            if note["input_id"] == entry["id"]:
                activities = entry["activity_items"]
                if note.get("corrected_at"):
                    day_text = "\n".join(item.get("value", "") for item in note["content"]["items"]
                                          if item.get("key") == "day")
                    activities = [item for item in activities if note_activities.still_told(item["text"], day_text)]
                result[note["id"]] = note_activities.note_photos(
                    activities, finished if active else photos, org_id,
                    entry["classroom_id"], entry["note_date"], note["child_id"])
    return result


def _note_requests(conn, user, items):
    def source_ids(notes):
        return {UUID(rid) for n in notes for line in n["content"]["items"]
                for rid in source_request_ids(line.get("source", {}))}

    org = user.org_id
    rooms = conn.execute(text("""
        SELECT id,classroom_id FROM daily_note_inputs WHERE org_id=:org AND id=ANY(:ids)
    """), dict(org=org, ids=list({n["input_id"] for n in items}))).all()
    active = {key: room for key, room in rooms if review.active(conn, key)}
    legacy = [n for n in items if n["input_id"] not in active]
    result = {}
    if legacy:
        result = {str(r["id"]): r for r in conn.execute(text("""
            SELECT id,type,status,child_id,source_note_id,body,created_at FROM requests
            WHERE org_id=:org AND (id=ANY(CAST(:ids AS uuid[])) OR source_note_id=ANY(CAST(:notes AS uuid[])))
        """), dict(org=org, ids=list(source_ids(legacy)), notes=[n["id"] for n in legacy])).mappings()}
    ids = source_ids(n for n in items if n["input_id"] in active)
    # shortcut: 08의 inquiries에 source_note_id가 추가되면 답장별 단건 조회를 없앤다.
    for key, room in active.items():
        children = {n["child_id"] for n in items if n["input_id"] == key}
        for child in children if user.role == "parent" else (None,):
            current = scope.child_in_scope(user, child, connection=conn)["classroom_id"] if child else room
            target = review.user_scope(conn, user, current, child)
            # 보호자와 아이는 현재 관계로 확인하고, 발송 당시 반에 남긴 본인 답장도 함께 읽는다.
            for classroom in {current, room}:
                inquiries = requests_port.inquiries(conn, org, replace(target, classroom_id=classroom))
                ids.update(r["id"] for r in inquiries if r["child_id"] in children)
    for rid in ids:
        try:
            result[str(rid)] = requests_port.get_request(conn, org, rid)
        except LookupError:
            continue  # 탈퇴로 사라진 원본은 상태를 덧붙이지 않는다.
    return result


def view(note, *, connection=None, requests=None, photos=None, user=None):
    result = {name: note[name] for name in ("id", "child_id", "note_date", "status", "content",
                                         "open_checks", "confirmed_at", "sent_at", "version", "corrected_at", "supplies_checked_at")}
    if requests is None or photos is None:
        with (transaction() if connection is None else nullcontext(connection)) as connection:
            if requests is None:
                requests = _note_requests(connection, user, [note])
            if photos is None:
                photos = photos_by_note(connection, note["org_id"], [note]).get(note["id"], [])
    result["photos"] = photos
    result["content"] = note_content(note["content"], {key: r for key, r in requests.items()
                                                    if r["child_id"] == note["child_id"]})
    if user and user.role == "parent":
        _publicize_document_sources(connection, note["org_id"], result["content"])
    result["replies"] = [{"request_id": r["id"], **{k: r[k] for k in ("body", "status", "created_at")}}
                         for r in sorted(requests.values(), key=lambda r: (r["created_at"], r["id"]))
                         if r["source_note_id"] == note["id"] and r["child_id"] == note["child_id"]]
    return result


def _publicize_document_sources(connection, org_id, content):
    from app.modules.documents.public_title import public_title

    source_ids = {item.get("source", {}).get("document_id") for item in content.get("items", [])
                  if item.get("source", {}).get("type") == "document"}
    source_ids.discard(None)
    if not source_ids:
        return
    rows = connection.execute(text("""
        SELECT id,doc_type,effective_from FROM documents
        WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[])) AND visibility IN ('parents','all')
    """), {"org": org_id, "ids": list(source_ids)}).mappings()
    titles = {str(row["id"]): public_title(row["doc_type"], row["effective_from"]) for row in rows}
    for item in content.get("items", []):
        source = item.get("source", {})
        if source.get("type") == "document" and source.get("document_id") in titles:
            source["document_title"] = titles[source["document_id"]]


def regenerate(user, input_id, background_tasks):
    with transaction() as connection:
        input_in_scope(user, input_id, connection=connection)
        require_complete(user, connection)
        values = {"id": input_id, "org": user.org_id}
        entry = connection.execute(text("SELECT * FROM daily_note_inputs WHERE id=:id AND org_id=:org FOR UPDATE"),
                                   values).mappings().one()
        if connection.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM daily_notes WHERE input_id=:id AND org_id=:org AND status='sent')
        """), values):
            raise ApiError(409, "INVALID_TRANSITION")
        kept_edited = len(edited_child_ids(connection, input_id))
        is_a = review.active(connection, input_id)
        if is_a:
            state = run_state(connection, input_id)
            started_at = state.get("draft_started_at", entry["created_at"])
        else:
            card = review.batch(connection, input_id)["draft"]
            started_at = datetime.fromisoformat(card["draft_started_at"]) if card.get("draft_started_at") else entry["created_at"]
        if (entry["draft_status"] in ("queued", "running") and
                (datetime.now(KST) - started_at).total_seconds() < settings.daily_note_writer_timeout):
            return {**draft_view(entry), "kept_edited": kept_edited}
        if is_a and entry["draft_status"] in ("queued", "running"):
            review.failed(connection, entry, "마감 시간 초과 후 교사 재생성")
        entry = connection.execute(text("""
            UPDATE daily_note_inputs SET draft_status='queued' WHERE id=:id AND org_id=:org RETURNING *
        """), values).mappings().one()
        requeued(connection, input_id, "user", user.id)
        if is_a:
            review.enqueue(connection, entry, state["input_version"] + 1)
        else:
            card_commands.merge_legacy_note_batch(connection, input_id, {
                "draft_started_at": datetime.now(KST).isoformat(), "regenerated_by": str(user.id)}, org_id=user.org_id)
    dispatch("daily_note", input_id, background_tasks)
    return {**draft_view(entry), "kept_edited": kept_edited}


def list_notes(user, note_date, classroom_id, page, size, sort, *, days=1):
    if user.role == "teacher" and classroom_id is None:
        raise ApiError(422, "VALIDATION_FAILED", fields=[{"field": "classroom_id", "problem": "담임은 반을 골라 주세요"}])
    start = date.fromordinal(max(1, note_date.toordinal() - days + 1))
    conditions = "n.org_id=:org AND (c.withdrawn_at IS NULL OR n.status='sent')"
    if classroom_id is not None:
        conditions += " AND i.classroom_id=:class"
    if user.role == "parent":
        conditions += """ AND n.status='sent' AND EXISTS (
            SELECT 1 FROM child_guardians g
            WHERE (g.child_id, g.org_id)=(n.child_id, n.org_id) AND g.user_id=:user)"""
    query = """ FROM daily_notes n JOIN daily_note_inputs i
                ON (i.id, i.org_id, i.note_date)=(n.input_id, n.org_id, n.note_date)
                JOIN children c ON (c.id, c.org_id)=(n.child_id, n.org_id) WHERE """ + conditions
    direction = "DESC" if sort.startswith("-") else "ASC"
    values = {"org": user.org_id, "date": note_date, "start": start, "class": classroom_id, "user": user.id,
              "limit": size, "offset": (page-1)*size}
    with transaction() as connection:
        if classroom_id is not None and user.role != "parent":
            scope.classroom_in_scope(user, classroom_id, connection=connection)
        history = {"previous_note_dates": dict(connection.execute(text(
            "SELECT n.child_id, max(n.note_date)" + query + " AND n.note_date<:start GROUP BY n.child_id"
        ), values).tuples().all())} if days > 1 else {}
        query += " AND n.note_date BETWEEN :start AND :date"
        gaps = missing_fields.for_class(connection, user, classroom_id, note_date)
        total = connection.scalar(text("SELECT count(*)" + query), values)
        pending = None if user.role == "parent" else pending_medications(connection, user.org_id, note_date, classroom_id, user=user)
        if values["offset"] >= total:
            return {"items": [], "total": total, "page": page, "size": size, "pending_medication_count": pending, **gaps, **history}
        items = connection.execute(text("SELECT n.*" + query +
                                   f" ORDER BY n.created_at {direction}, c.created_at {direction},"
                                   f" c.id {direction}, n.id {direction} LIMIT :limit OFFSET :offset"),
                                   values).mappings().all()
        requests = _note_requests(connection, user, items)
        photos = photos_by_note(connection, user.org_id, items)
        return {"items": [{**view(row, connection=connection, requests=requests,
                                  photos=photos.get(row["id"], []), user=user),
                           "input_id": row["input_id"]} for row in items],
                "total": total, "page": page, "size": size, "pending_medication_count": pending, **gaps, **history}


def pending_medications(connection, org_id, note_date, classroom_id, *, user=None):
    """그날 들어온 투약 요청 중 아직 완료하지 않은 수. 알림장 발송은 막지 않고 화면 안내에만 써요."""
    if user and config.settings.agent_design == "a":
        rooms = [classroom_id] if classroom_id else connection.scalars(
            text("SELECT id FROM classrooms WHERE org_id=:org"), dict(org=org_id))
        return sum(r["type"] == "medication" and r["status"] in ("received", "assigned")
                   for room in rooms for r in care_requests(
                       connection, review.user_scope(connection, user, room), note_date))
    return connection.scalar(text("""
        SELECT count(*) FROM requests r
        WHERE r.org_id=:org AND r.type='medication' AND r.status IN ('received','assigned')
          AND (CAST(:class AS uuid) IS NULL OR r.classroom_id=CAST(:class AS uuid))
          AND COALESCE(r.care_date,(r.created_at AT TIME ZONE 'Asia/Seoul')::date)=:day
          AND EXISTS (SELECT 1 FROM child_guardians g
                      WHERE (g.child_id,g.org_id,g.user_id)=(r.child_id,r.org_id,r.requester_id))
    """), {"org": org_id, "class": classroom_id, "day": note_date})


def _check_sources(user, content, child_id, connection):
    if content is None:
        return
    child_room = None
    for line in content.items:
        if line.source.type == "request":
            for rid in source_request_ids(line.source.model_dump(mode="json")):
                request = scope.request_in_scope(user, rid, connection=connection)
                if request["child_id"] != child_id or (
                        line.key in ("medication", "pickup") and request["type"] != line.key):
                    raise ApiError(422, "VALIDATION_FAILED", field="content.items[].source.request_id")
        if line.source.type == "document":
            row = audit.document(connection, user, line.source.document_id, child_id)
            rooms = row["classroom_ids"]
            if rooms and child_room is None:
                child_room = scope.child_in_scope(user, child_id, connection=connection)["classroom_id"]
            if row["visibility"] not in ("parents", "all") or (rooms and child_room not in rooms):
                raise ApiError(422, "VALIDATION_FAILED", field="content.items[].source.document_id")


def patch(user, note_id, body):
    with transaction() as connection:
        scoped = scope.note_in_scope(user, note_id, connection=connection)
        _check_sources(user, body.content, scoped["child_id"], connection)
        connection.execute(text("SELECT id FROM daily_note_inputs WHERE id=:id AND org_id=:org FOR UPDATE"),
                           {"id": scoped["input_id"], "org": user.org_id})
        note = connection.execute(text("SELECT * FROM daily_notes WHERE id=:id AND org_id=:org FOR UPDATE"),
                                  {"id": note_id, "org": user.org_id}).mappings().one()
        if note["status"] == "sent":
            raise ApiError(409, "INVALID_TRANSITION")
        if body.version is not None and body.version != note["version"]:
            raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=note["version"])
        validate_content(body.content.model_dump(mode="json") if body.content is not None else note["content"])
        if not set(body.resolved_checks).issubset({c["id"] for c in note["open_checks"]}):
            raise ApiError(409, "INVALID_TRANSITION", open_checks=note["open_checks"])
        input_supplies = connection.scalar(text(
            "SELECT supplies FROM daily_note_inputs WHERE id=:id"), {"id": note["input_id"]}) or ""
        content = restore_supplies(
            body.content.model_dump(mode="json", exclude_none=True) if body.content is not None else note["content"],
            note["open_checks"], body.resolved_checks, input_supplies)
        validate_content(content)
        resolved_ids = resolved_for_patch(
            note["content"], content, note["open_checks"], body.resolved_checks,
            input_supplies, edited=body.content is not None)
        remaining = [c for c in note["open_checks"] if c["id"] not in resolved_ids]
        if body.confirm and remaining:
            raise ApiError(409, "INVALID_TRANSITION", open_checks=remaining)
        updated = connection.execute(text("""
            UPDATE daily_notes SET content=CAST(:content AS jsonb), open_checks=CAST(:checks AS jsonb),
                status=:status, confirmed_by=:actor, confirmed_at=:at, version=version+:increment
            WHERE id=:id AND org_id=:org RETURNING *
        """), {"id": note_id, "org": user.org_id, "checks": json.dumps(remaining), "increment": int(body.content is not None or content != note["content"]),
               "content": json.dumps(content),
               "status": "ready" if body.confirm else ("needs_check" if remaining else "draft"),
               "actor": user.id if body.confirm else None, "at": datetime.now(KST) if body.confirm else None}).mappings().one()
        if updated["content"] != note["content"]:
            audit.record_edit(connection, note, updated, user.id)
        audit.resolved(connection, note, updated, user.id, resolved_ids)
        if (any(c["item_key"] == "supplies" for c in note["open_checks"])
                and not any(c["item_key"] == "supplies" for c in remaining)
                and review.active(connection, note["input_id"])
                and not connection.scalar(text(
                    "SELECT EXISTS(SELECT 1 FROM daily_notes n, jsonb_array_elements(n.open_checks) c "
                    "WHERE n.input_id=:id AND n.org_id=:org AND c->>'item_key'='supplies')"),
                    {"id": note["input_id"], "org": user.org_id})):
            review.release_supplies(connection, user, note["input_id"])
        if note["status"] == "ready" and updated["status"] != "ready":
            record(connection, updated, "returned", actor_id=user.id, from_status="ready")
        if note["status"] == "needs_check" and updated["status"] == "draft":
            record(connection, updated, "checked", actor_id=user.id, from_status="needs_check")
        if body.confirm:
            record(connection, updated, "daily_note_confirmed", actor_id=user.id, from_status=note["status"])
        return {"note": view(updated, connection=connection, user=user)}


def _notify_guardians(connection, note, kind, dedupe_prefix, now):
    guardians = connection.execute(text("""
        SELECT u.id, u.role FROM child_guardians g JOIN users u ON (u.id, u.org_id)=(g.user_id, g.org_id)
        WHERE g.child_id=:child AND g.org_id=:org AND u.role='parent' AND u.is_active
    """), {"child": note["child_id"], "org": note["org_id"]}).mappings()
    for guardian in guardians:
        connection.execute(text("""
            INSERT INTO notifications (org_id, recipient_id, subject_type, subject_id, kind, title,
                                       dedupe_key, deliver_after)
            VALUES (:org, :recipient, 'daily_note', :note, :kind, :title, :key, :after)
            ON CONFLICT (dedupe_key) DO NOTHING
        """), {"org": note["org_id"], "recipient": guardian["id"], "note": note["id"],
               "kind": kind, "title": notification_title(kind), "key": f"{dedupe_prefix}:{guardian['id']}",
               "after": deliver_after(now, guardian["role"], user_id=guardian["id"])})


def correct(user, note_id, body):
    with transaction() as connection:
        scoped = scope.note_in_scope(user, note_id, connection=connection)
        connection.execute(text("SELECT id FROM daily_note_inputs WHERE id=:id AND org_id=:org FOR UPDATE"),
                           {"id": scoped["input_id"], "org": user.org_id})
        note = connection.execute(text("SELECT * FROM daily_notes WHERE id=:id AND org_id=:org FOR UPDATE"),
                                  {"id": note_id, "org": user.org_id}).mappings().one()
        if note["status"] != "sent":
            raise ApiError(409, "INVALID_TRANSITION")
        if note["version"] != body.version:
            raise ApiError(409, "CARD_VERSION_CONFLICT", current_version=note["version"])
        _check_sources(user, body.content, note["child_id"], connection)
        now = datetime.now(KST)
        content = restore_supplies(body.content.model_dump(mode="json", exclude_none=True), [], [],
            connection.scalar(text("SELECT supplies FROM daily_note_inputs WHERE id=:id"), {"id": note["input_id"]}))
        content = corrected_meals(note["content"], content)
        updated = connection.execute(text("""
            UPDATE daily_notes SET content=CAST(:content AS jsonb), corrected_at=:now, version=version+1,
                supplies_checked_at=CASE WHEN :changed THEN NULL ELSE supplies_checked_at END
            WHERE id=:id AND org_id=:org RETURNING *
        """), {"id": note_id, "org": user.org_id, "now": now,
               "content": json.dumps(content), "changed": supplies_changed(note["content"], content)}).mappings().one()
        audit.record_sent_version(connection, updated, now, body.reason_text, note)
        record(connection, updated, "daily_note_corrected", actor_id=user.id, from_status="sent",
               reason_text=body.reason_text, version=updated["version"])
        _notify_guardians(connection, updated, "note_corrected",
                          f"daily_note_corrected:{note_id}:{updated['version']}", now)
        return {"note": view(updated, connection=connection, user=user)}


def send(user, body):
    with transaction() as connection:
        scope.classroom_in_scope(user, body.classroom_id, connection=connection)
        values = {"org": user.org_id, "class": body.classroom_id, "date": body.note_date}
        entry = connection.execute(text("""
            SELECT * FROM daily_note_inputs WHERE org_id=:org AND classroom_id=:class AND note_date=:date FOR UPDATE
        """), values).mappings().one_or_none()
        if entry is None:
            return {"sent_count": 0}
        if entry["draft_status"] != "succeeded":
            raise ApiError(409, "NOTE_BATCH_BLOCKED", blocked=[])
        values["input"] = entry["id"]
        selected = connection.execute(text("""
            SELECT * FROM daily_notes WHERE org_id=:org AND input_id=:input AND status<>'sent'
              AND EXISTS (SELECT 1 FROM children c WHERE (c.org_id,c.id)=(daily_notes.org_id,daily_notes.child_id)
                          AND c.withdrawn_at IS NULL) ORDER BY id FOR UPDATE
        """), values).mappings().all()
        blocked = [{"note_id": n["id"], "child_id": n["child_id"], "open_checks": n["open_checks"]}
                   for n in selected if n["status"] != "ready" or n["open_checks"]]
        blocked.extend({"note_id": None, "child_id": c["child_id"], "status": "missing", "open_checks": []}
                       for c in batch_view(connection, entry["id"], user.org_id)["children"] if c["status"] == "missing")
        if blocked:
            raise ApiError(409, "NOTE_BATCH_BLOCKED", blocked=blocked)
        for note in selected:
            validate_content(note["content"])
        selected = [{**n, "content": restore_supplies(n["content"], n["open_checks"], [], entry["supplies"])}
                    for n in selected]
        for note in selected:
            validate_content(note["content"])
        now = datetime.now(KST)
        snapshot = audit.care_snapshot(connection, entry, user) if selected else None
        for note in selected:
            connection.execute(text("UPDATE daily_notes SET status='sent', sent_at=:now,content=CAST(:content AS jsonb) WHERE id=:id AND org_id=:org"),
                               {"id": note["id"], "org": user.org_id, "now": now, "content": json.dumps(note["content"])})
            audit.sent(connection, note, user.id, now, snapshot, entry["supplies"])
            _notify_guardians(connection, note, "note_sent", f"daily_note:{note['id']}", now)
        if not any(c["status"] != "sent" for c in batch_view(connection, entry["id"], user.org_id)["children"]):
            if review.active(connection, entry["id"]):
                from app.modules.cards.cards import touch

                review.release_supplies(connection, user, entry["id"])
                card = review.batch(connection, entry["id"])
                if card["status"] != "done":
                    touch(connection, card, "done")
            else:
                connection.execute(text("""
                    UPDATE cards SET status='done', version=version+1, updated_at=:now, closed_at=:now
                    WHERE org_id=:org AND subject_type='daily_note_batch' AND subject_id=:input AND status<>'done'
                """), {**values, "now": now})
    return {"sent_count": len(selected)}


def revision(user, review_id):
    """보낸 본문을 보존하고 새 활동만 오늘 하루 줄에 덧붙인다."""
    require_complete(user)
    with transaction() as conn:
        row = conn.execute(text("""
            SELECT i.org_id,i.classroom_id,n.child_id,n.version,n.id,n.content,v.activities
            FROM daily_note_revisions v JOIN agent_reviews r ON r.id=v.review_id AND r.org_id=v.org_id
            JOIN daily_notes n ON n.id=r.daily_note_id AND n.org_id=r.org_id AND n.child_id=r.child_id
            JOIN daily_note_inputs i ON i.id=n.input_id AND i.org_id=n.org_id
            WHERE v.review_id=:id AND v.org_id=:org AND r.assignee_id=:user AND i.classroom_id=r.classroom_id
              AND n.id=v.note_id AND n.version=v.version AND n.status='sent'
        """), dict(id=review_id, org=user.org_id, user=user.id)).mappings().one_or_none()
        if not row:
            raise ApiError(404, "NOT_FOUND")
        target = review.close_scope(conn, user, row["classroom_id"], row["child_id"])
        items = [dict(line) for line in row["content"]["items"]]
        day = next((line for line in items if line["key"] == "day"), None)
        if day:
            day["value"] += "\n" + row["activities"]
        else:
            items.insert(0, dict(key="day", label="오늘 하루", value=row["activities"],
                                 source={"type": "teacher_input"}))
        validate_content({"items": items})
        return dict(daily_note_id=row["id"], version=row["version"], content={"items": items})
