"""받은함은 staff_inbox, 원장 현황은 director_overview에서 읽어요."""

from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import text

from agents.guardrails.injection import suspicious_chunk
from app.api.labels import note_batch_label, staff_label
from app.core import scope
from app.core.care import request_intent
from app.core.constants import CARE_REQUEST_TYPES
from app.core.db import transaction
from app.core.log_policy import visible_events
from app.core.request_rules import done_first, finished_at, my_turn, wrap_up_left
from app.core.schedule import KST
from app.modules.cards import commands
from app.modules.consultations.cancellation import is_cancelled
from app.modules.orchestration import store
from app.modules.requests import ports
from app.modules.requests.complaints import repeat_count
from app.modules.requests.requests import _expire, _expire_due, _hold_until, source_note
from app.modules.daily_notes.notes import batch_view, batch_views

FILTERS = ("unassigned", "needs_review", "uncertain", "on_hold", "in_progress", "done")


PERSONAL_LABELS = {"care_request": "보호자 요청", "daily_note": "보낸 알림장", "daily_record": "담임 메모",
                   "photo_activity": "사진 속 활동"}


def requester_fields(connection, req):
    names = connection.execute(text("""
        SELECT c.display_name AS child_name,u.display_name AS requester_name
        FROM users u LEFT JOIN children c ON c.id=:child AND c.org_id=u.org_id
        WHERE u.id=:user AND u.org_id=:org
    """), {"child": req["child_id"], "user": req["requester_id"], "org": req["org_id"]}).mappings().one()
    return {"child_id": req["child_id"], **names}


def consult_context(connection, req):
    """상담 카드가 앞뒤 사정을 알게 하는 칸: 취소·시간 바꾸기 기록, '맞는 시간 없음'으로 적은 글, 이어서 보낸 앞 요청."""
    from app.modules.consultations.cancellation import history
    empty = {"cancellations": [], "parent_wish": None, "previous_request": None}
    if req is None:
        return empty
    wish = connection.execute(text("""
        SELECT detail->>'preferred_times' AS text,created_at AS at FROM events
        WHERE org_id=:org AND request_id=:id AND detail ? 'preferred_times' ORDER BY id DESC LIMIT 1
    """), {"org": req["org_id"], "id": req["id"]}).mappings().one_or_none() if req["type"] == "consultation" else None
    # 앞 요청은 같은 반일 때만 보여요. 반이 바뀐 뒤의 옛 요청은 지금 담임의 범위가 아니에요.
    prev = connection.execute(text("""
        SELECT id,type,title,body,status,created_at FROM requests
        WHERE org_id=:org AND id=:prev AND classroom_id=:room
    """), {"org": req["org_id"], "prev": req["previous_request_id"], "room": req["classroom_id"]}).mappings().one_or_none() \
        if req.get("previous_request_id") else None
    return {
        "cancellations": history(connection, req["org_id"], req["id"]) if req["type"] == "consultation" else [],
        "parent_wish": dict(wish) if wish else None,
        "previous_request": dict(prev) | {"cancellations": history(connection, req["org_id"], prev["id"])} if prev else None,
    }


def staff_request(connection, req, card_kind=None):
    return {
        k: req[k]
        for k in (
            "id",
            "type",
            "title",
            "body",
            "status",
            "risk_level",
            "risk_category",
            "parent_confirmed_at",
            "classroom_id",
            "created_at",
            "updated_at",
            "missing_fields",
        )
    } | {
        **requester_fields(connection, req),
        "intent": request_intent(req["type"], req["intent"]),
        "repeat_count": repeat_count(connection, req),
        "status_label": staff_label(req["status"], req["type"], card_kind=card_kind,
                                    consult_cancelled=is_cancelled(connection, req)),
        "hold_until": _hold_until(connection, req),
        "source_note": source_note(connection, req),
    }


def _visible(connection, user):
    # 반 없는 개인 규칙 카드는 소유자/배정자만, 원장은 같은 기관 전체를 읽어요.
    return [
        dict(row)
        for row in connection.execute(
            text("""
        SELECT c.*,CASE WHEN i.inbox_filter='in_progress' AND c.kind='director_report'
                          AND r.type IN ('medication','pickup') THEN 'needs_review'
                        ELSE i.inbox_filter END AS inbox_filter, -- 돌봄 접수는 보고 뒤에도 상태가 그대로라 뷰가 진행 중으로 본다
               r.classroom_id AS request_classroom,n.classroom_id AS note_classroom,
               r.child_id,ch.display_name AS child_name,u.display_name AS requester_name,
               room.id AS display_classroom,room.name AS classroom_name,person.display_name AS assignee_name,
               person.role AS assignee_role
        FROM cards c JOIN staff_inbox i ON i.card_id=c.id
        LEFT JOIN requests r ON (r.id,r.org_id)=(c.request_id,c.org_id)
        LEFT JOIN children ch ON (ch.id,ch.org_id)=(r.child_id,r.org_id)
        LEFT JOIN users u ON (u.id,u.org_id)=(r.requester_id,r.org_id)
        LEFT JOIN daily_note_inputs n ON c.subject_type='daily_note_batch' AND (n.id,n.org_id)=(c.subject_id,c.org_id)
        LEFT JOIN memory_rules mr ON c.subject_type='memory_rule' AND (mr.id,mr.org_id)=(c.subject_id,c.org_id)
        LEFT JOIN LATERAL (SELECT s.classroom_id FROM classroom_staff s
            WHERE s.org_id=c.org_id AND s.user_id=coalesce(mr.owner_id,c.assignee_id)
              AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
              AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)
            ORDER BY s.created_at,s.classroom_id LIMIT 1) owner_class ON true
        LEFT JOIN classrooms room ON (room.id,room.org_id)=(coalesce(r.classroom_id,n.classroom_id,owner_class.classroom_id),c.org_id)
        LEFT JOIN users person ON (person.id,person.org_id)=(c.assignee_id,c.org_id)
        WHERE c.org_id=:org AND (:director OR c.assignee_id=:user OR EXISTS (
            SELECT 1 FROM classroom_staff s WHERE s.org_id=c.org_id AND s.user_id=:user
              AND s.classroom_id=coalesce(r.classroom_id,n.classroom_id)
              AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE)
              AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE))) ORDER BY c.id
    """),
            {"org": user.org_id, "user": user.id, "director": user.role == "director"},
        ).mappings()
    ]


def _expire_visible(connection, user):
    """기한이 지난 요청을 먼저 처리하고, 지금 보이는 카드를 돌려줘요."""
    cards = _visible(connection, user)
    due = _expire_due(connection, user.org_id, {row["request_id"] for row in cards if row["request_id"]})
    for request_id in sorted(due):
        _expire(connection, ports.get_request(connection, user.org_id, request_id))
    return _visible(connection, user) if due else cards


def _choice_counts(connection, org_id, cards):
    """상담 시간 카드마다 보호자가 고른 시간 수. 카드 수만큼 묻지 않고 한 번에 읽어요."""
    counts = {str(c["id"]): 0 for c in cards if c["kind"] == "consult_slots"}
    if counts:
        counts.update(connection.execute(text("""
            SELECT card_id::text,count(*) FROM consultation_slots
            WHERE org_id=:org AND card_id=ANY(CAST(:ids AS uuid[])) AND status='chosen_by_parent' GROUP BY card_id
        """), {"org": org_id, "ids": list(counts)}).all())
    return counts


def _item(connection, card, req, batches, choices):
    check = card["check_result"]
    note_batch = batches.get(card["subject_id"]) if card["subject_type"] == "daily_note_batch" else None
    return {k: card[k] for k in ("id", "kind", "status", "version", "request_id", "due_at", "hold_until")} | {
        **{k: card[k] for k in ("child_id", "child_name", "requester_name")},
        "status_label": staff_label(req["status"], req["type"], card_kind=card["kind"],
                                    consult_cancelled=is_cancelled(connection, req))
        if req
        else note_batch_label(card["status"], note_batch["draft_status"], card["draft"].get("validation_result"))
        if note_batch
        else "확인 필요"
        if card["status"] == "pending"
        else "완료",
        "request_type": req["type"] if req else None,
        "intent": request_intent(req["type"], req["intent"]) if req else None,
        "title": (req["title"] or req["body"].split("\n")[0][:40]) if req else card["draft"].get("summary", ""),
        "urgency": req["urgency"] if req else None,
        "risk_level": req["risk_level"] if req else None,
        "risk_category": req["risk_category"] if req and req["risk_level"] == "urgent" else None,
        "is_urgent": bool(req and "urgent" in (req["risk_level"], req["type"] in CARE_REQUEST_TYPES and req["urgency"])),
        "repeat_count": repeat_count(connection, req) if req else None,
        "check": {"passed": check["passed"], "issue_count": len(check.get("issues", []))} if check else None,
        "parent_choice_count": choices.get(str(card["id"])),
        "classroom": {"id": card["display_classroom"], "name": card["classroom_name"]} if card["display_classroom"] else None,
        "assignee": {"id": card["assignee_id"], "display_name": card["assignee_name"], "role": card["assignee_role"]}
        if card["assignee_name"] is not None else None,
        "is_delayed": bool(card["due_at"] and card["due_at"] < datetime.now(KST)),
        "note_batch": note_batch,
        "received_at": card["created_at"],
        "finished_at": finished_at(card["status"], card["closed_at"], req and req["status"], req and req["closed_at"]),
    }


def _bucket(connection, user, card, req):
    """담당이 바뀐 글은 옛 담임에게 '선생님 차례'가 아니에요. 반 글이라 '대기 중'에서는 계속 보여요.
    원장에게 올라간 보고(다침 같은 긴급)는 옮기지 않아요. 담임도 바로 알아야 해서 전처럼 맨 앞 목록에 있어요.
    나머지를 알려 드리기로 하고 보낸 문의는 마무리할 때까지 '선생님 차례'에 남아요. 보호자가 이어 쓰면 새 카드가 맡아요."""
    bucket = card["inbox_filter"]
    if (card["kind"] == "consult_slots" and card["status"] == "done" and card["assignee_id"] is None
            and req and req["status"] == "sent_or_booked"):
        return "unassigned"  # 상담을 잡은 뒤 담임이 빠졌어요. 원장이 맡을 선생님을 정해요
    if bucket == "on_hold" and card["assignee_id"] is None:
        return "unassigned"  # 미뤄 둔 글도 담임이 빠지면 원장이 먼저 봐야 해요. 다시 볼 날은 그대로예요
    if bucket == "in_progress" and commands.after_booking(connection, card, req):
        bucket = "needs_review"  # 상담을 잡은 뒤 보호자가 이어 쓴 글이에요
    if (bucket == "done" and req and req["type"] == "inquiry" and req["status"] == "sent_or_booked"
            and card["kind"] == "reply_draft" and card["status"] == "done" and wrap_up_left(req["type"], card["draft"])
            and not commands.passed_over(connection, card)):
        bucket = "needs_review"
    moved = card["kind"] != "director_report" and not my_turn(user, card["assignee_id"])
    return "in_progress" if moved and bucket in ("needs_review", "uncertain") else bucket


def without_finished_reports(cards):
    """지시를 마친 보고는 같은 글의 답장 카드가 이어받아요. 한 글이 '완료'와 '확인 필요'에 함께 보이지 않게 그 카드만 남겨요."""
    others = {c["request_id"] for c in cards if c["kind"] != "director_report" and c["status"] != "rejected"}
    return [c for c in cards if c["kind"] != "director_report" or c["status"] != "done" or c["request_id"] not in others]


def listing(user, filter, request_type, risk_level, kind, assignee, page, size):
    with transaction() as connection:
        cards = [
            card
            for card in without_finished_reports(_expire_visible(connection, user))
            if (not kind or card["kind"] == kind) and (not assignee or card["assignee_id"] == user.id)
        ]
        # 건수를 세려고 카드를 다 만들어요. 카드마다 요청을 따로 읽으면 사진이 몰려 CPU가 모자랄 때 받은함부터 느려져요.
        requests = ports.get_requests(connection, user.org_id, {card["request_id"] for card in cards if card["request_id"]})
        batches = batch_views(connection, {c["subject_id"] for c in cards if c["subject_type"] == "daily_note_batch"}, user.org_id)
        choices = _choice_counts(connection, user.org_id, cards)
        candidates = [(_item(connection, card, requests.get(card["request_id"]), batches, choices), _bucket(connection, user, card, requests.get(card["request_id"])))
                      for card in cards]
        candidates = [(row if bucket == "done" else row | {"finished_at": None}, bucket)
                      for row, bucket in candidates if not risk_level or row["risk_level"] == risk_level]
        type_selected = (
            [(row, bucket) for row, bucket in candidates if bucket == filter]
            if filter
            else [(row, bucket) for row, bucket in candidates if bucket != "done"]
        )
        type_counts = {
            key: sum(row["request_type"] == key for row, _ in type_selected)
            for key in ("complaint", "consultation", "inquiry")
        }
        type_counts["all"] = len(type_selected)
        if request_type and request_type != "all":
            candidates = [(row, bucket) for row, bucket in candidates if row["request_type"] == request_type]
        counts = Counter(bucket for _, bucket in candidates)
        selected = (
            [row for row, bucket in candidates if bucket == filter]
            if filter
            else [row for row, bucket in candidates if bucket != "done"]
        )
        now = datetime.now(KST)
        selected.sort(
            key=lambda row: (not row["is_urgent"], row["due_at"] is None, row["due_at"] or now, str(row["id"]))
        )
        if filter == "done":
            selected = done_first(selected)
        return {
            "items": selected[(page - 1) * size : page * size],
            "total": len(selected),
            "page": page,
            "size": size,
            "counts": {key: counts[key] for key in FILTERS},
            "type_counts": type_counts,
        }


def detail(user, card_id):
    with transaction() as connection:
        card = dict(scope.card_in_scope(user, card_id, connection=connection))
        req = None
        if card["request_id"]:
            req = _expire(connection, ports.get_request(connection, user.org_id, card["request_id"]))
            card = dict(scope.card_in_scope(user, card_id, connection=connection))
        evidence = [
            dict(row)
            for row in connection.execute(
                text("""
            SELECT e.chunk_id,
                   (d.visibility IN ('parents','all')
                    AND (d.doc_type<>'law' OR d.source<>'public_api'
                         OR (split_part(d.title,' ',1)<>'' AND strpos(:draft_text,split_part(d.title,' ',1))>0))) AS parent_visible,
                   d.title AS document_title,ch.location,coalesce(d.effective_from,d.created_at::date) AS effective_from,
                   coalesce(e.quote,'') AS quote,(d.status='active'
                     AND (d.effective_to IS NULL OR d.effective_to>=CURRENT_DATE)) AS is_current
            FROM card_evidence e JOIN document_chunks ch ON (ch.id,ch.org_id)=(e.chunk_id,e.org_id)
            JOIN documents d ON (d.id,d.org_id)=(ch.document_id,ch.org_id)
            WHERE e.card_id=:id AND e.org_id=:org ORDER BY e.rank,ch.id
        """),
                {"id": card_id, "org": user.org_id, "draft_text": str((card["draft"] or {}).get("text") or "")},
            ).mappings()
        ]
        warnings = []
        if any(not e["is_current"] for e in evidence):
            warnings.append("stale_evidence")
        personal = (card["draft"].get("note_evidence") or card["draft"].get("record_evidence")
                    or card["draft"].get("care_evidence") or card["draft"].get("photo_evidence"))
        # 담임이 어느 기록을 보면 되는지 알게 개인 근거도 같은 칸에 싣는다. 같은 제목은 한 줄로 묶는다.
        shown = {}
        for row in [r for key in ("care_evidence", "note_evidence", "record_evidence", "photo_evidence")
                    for r in card["draft"].get(key) or []]:
            day = row.get("request_date") or row.get("note_date") or row.get("record_date") or row.get("activity_date")
            item = shown.setdefault(row["title"], dict(document_title=row["title"], location=PERSONAL_LABELS[row["source"]],
                                                       effective_from=day, quote="", is_current=True))
            item["quote"] = "\n".join(filter(None, (item["quote"], row["quote"])))
        evidence += shown.values()
        # 코드가 '요청이 없어요'라고 답한 카드는 근거를 못 찾은 것이 아니다.
        personal = personal or (card["check_result"] or {}).get("note")
        has_reply = card["kind"] == "reply_draft"
        if has_reply and req and req["type"] == "consultation" and card["draft"].get("text"):
            # 다른 날짜를 되묻는 정해진 글이에요. 자료로 답한 글이 아니라 근거·검사 경고를 붙이지 않아요.
            has_reply = not connection.scalar(text(
                "SELECT EXISTS (SELECT FROM agent_reviews WHERE org_id=:org AND card_id=:id AND kind='needs_info')"),
                {"org": user.org_id, "id": card_id})
        if has_reply and ((not evidence and not personal) or card["draft"].get("no_evidence")):
            warnings.append("no_evidence")
        if card["draft"].get("law_unchecked"):
            warnings.append("law_unchecked")
        if has_reply and card["check_result"] is None:
            warnings.append("check_unavailable")
        if card["draft"].get("notify_failed"):
            warnings.append("notify_failed")
        messages = ports.display_messages(connection, user.org_id, req["id"], user.id) if req else []
        if has_reply and any(m["sender_role"] == "parent" and suspicious_chunk(m["body"]) for m in messages):
            warnings.append("partly_hidden")  # AI에 보낸 복사본에서만 가렸다. 담임은 원문을 그대로 본다.
        annotations = (
            connection.execute(
                text("""
            SELECT DISTINCT ON (a.decision) a.decision,a.reason_text AS text,a.created_at AS at,u.id,u.display_name
            FROM approvals a JOIN cards c ON (c.id,c.org_id)=(a.card_id,a.org_id)
            JOIN users u ON (u.id,u.org_id)=(a.decided_by,a.org_id)
            WHERE c.request_id=:request AND c.org_id=:org AND a.decision IN ('instruct','escalate')
              AND (:legacy OR EXISTS (SELECT FROM agent_reviews x JOIN agent_reviews y USING (org_id,dispatch_id)
                              WHERE x.org_id=:org AND x.card_id=:card AND y.card_id=c.id)
                   OR EXISTS (SELECT FROM agent_reviews x  -- 새 글 뒤에도 그 질문의 원문 위치를 덮는 카드에 남는 지시
                              JOIN agent_dispatch dx ON (dx.org_id,dx.id)=(x.org_id,x.dispatch_id)
                              JOIN agent_dispatch dy ON dy.org_id=dx.org_id AND dy.incident_id=dx.incident_id
                                AND dy.work_type=dx.work_type AND dx.evidence_start<=dy.evidence_start
                                AND dy.evidence_end<=dx.evidence_end
                              JOIN agent_reviews y ON (y.org_id,y.dispatch_id)=(dy.org_id,dy.id)
                              WHERE x.org_id=:org AND x.card_id=:card AND y.card_id=c.id))
            ORDER BY a.decision,a.id DESC
        """),
                {"request": card["request_id"], "org": user.org_id, "card": card_id,
                 "legacy": store.started_design(connection, "request", req["id"]) == "legacy"},
            )
            .mappings()
            .all()
            if req
            else []
        )
        instruction = next((row for row in annotations if row["decision"] == "instruct"), None)
        escalation = next((row for row in annotations if row["decision"] == "escalate"), None)
        if instruction and card["kind"] == "reply_draft":
            # 지시에 아이 건강·가정 이야기가 들어갈 수 있어 AI에는 보내지 않고, 답을 고칠 선생님에게만 보여요.
            evidence.append(dict(document_title="원장님 지시", location="원장님 지시", quote=instruction["text"], is_current=True,
                                 source_kind="director_instruction",
                                 effective_from=instruction["at"].astimezone(KST).date()))
        rule = (
            connection.execute(
                text("SELECT id,reason_code,rule_text,status FROM memory_rules WHERE id=:id AND org_id=:org"),
                {"id": card["subject_id"], "org": user.org_id},
            )
            .mappings()
            .one_or_none()
            if card["kind"] == "rule_proposal"
            else None
        )
        choices = (
            connection.execute(
                text("""
            SELECT s.id AS slot_id,lower(s.period) AS start,upper(s.period) AS end,r.name AS room,s.chosen_at
            FROM consultation_slots s JOIN rooms r ON (r.id,r.org_id)=(s.room_id,s.org_id)
            WHERE s.card_id=:id AND s.org_id=:org AND s.status='chosen_by_parent' ORDER BY s.id
        """),
                {"id": card_id, "org": user.org_id},
            )
            .mappings()
            .all()
        )
        timeline = [
            dict(row)
            for row in connection.execute(
                text(f"""SELECT * FROM events
            WHERE org_id=:org AND (request_id=:request OR card_id=:id) AND {visible_events()} ORDER BY id"""),
                {"org": user.org_id, "request": card["request_id"], "id": card_id},
            ).mappings()
        ]
        note_batch = batch_view(connection, card["subject_id"], card["org_id"]) if card["subject_type"] == "daily_note_batch" else None
        assignee = connection.execute(text("SELECT id,display_name,role FROM users WHERE id=:id AND org_id=:org"),
                                      {"id": card["assignee_id"], "org": user.org_id}).mappings().one_or_none()
        passed_over = bool(req) and card["kind"] == "reply_draft" and commands.passed_over(connection, card)
        return {
            "card": {k: card[k] for k in ("id", "kind", "status", "version", "draft", "check_result", "check_attempts")}
            | {"summary": card["draft"].get("summary", ""), "note_batch": note_batch,
               "assignee": dict(assignee) if assignee else None, "my_turn": my_turn(user, card["assignee_id"]),
               "after_booking": commands.after_booking(connection, card, req),
               "passed_over": passed_over, "next_card_id": commands.next_card(connection, card) if passed_over else None,
               "status_label": note_batch_label(card["status"], note_batch["draft_status"], card["draft"].get("validation_result")) if note_batch else None},
            "request": staff_request(connection, req, card["kind"]) if req else None,
            "messages": messages,
            "evidence": evidence,
            "warnings": warnings,
            "parent_choices": [
                {
                    "slot_id": row["slot_id"],
                    "period": {"start": row["start"], "end": row["end"]},
                    "room": row["room"],
                    "chosen_at": row["chosen_at"],
                    "hold_expires_at": row["chosen_at"] + timedelta(hours=24),
                }
                for row in choices
            ],
            "requested_mode": req["consult_mode"] if req else None,
            **consult_context(connection, req),
            "rule": dict(rule) if rule else None,
            "director_instruction": {
                "text": instruction["text"],
                "by": {"id": instruction["id"], "display_name": instruction["display_name"]},
                "at": instruction["at"],
            }
            if instruction
            else None,
            "escalation_note": {"text": escalation["text"],
                                "by": {"id": escalation["id"], "display_name": escalation["display_name"]},
                                "at": escalation["at"]} if escalation and escalation["text"] else None,
            "timeline": timeline,
        }


def overview(user):
    with transaction() as connection:
        _expire_visible(connection, user)
        row = (
            connection.execute(text("SELECT * FROM director_overview WHERE org_id=:org"), {"org": user.org_id})
            .mappings()
            .one_or_none()
        )
        result = {
            k: int(row[k]) if row else 0
            for k in ("unassigned", "waiting", "delayed", "done_today", "completed_unconfirmed")
        }
        # 미뤄 두었거나 상담을 잡은 뒤 담임이 빠진 카드도 받은함 '미배정'과 같이 세요(_bucket).
        result["unassigned"] += connection.scalar(text("""
            SELECT count(*) FROM staff_inbox WHERE org_id=:org AND assignee_id IS NULL
              AND (inbox_filter='on_hold' OR kind='consult_slots' AND card_status='done' AND request_status='sent_or_booked')
        """), {"org": user.org_id})
        # 답장이 이어받은 보고는 끝낸 글로 세지 않아요(without_finished_reports).
        result["done_today"] -= connection.scalar(text("""
            SELECT count(*) FROM cards c WHERE c.org_id=:org AND c.kind='director_report' AND c.status='done'
              AND c.closed_at>=date_trunc('day',now()) AND EXISTS (SELECT FROM cards o WHERE o.org_id=c.org_id
                AND o.request_id=c.request_id AND o.kind<>'director_report' AND o.status<>'rejected')
        """), {"org": user.org_id})
        from app.modules.documents import compare_review, event_review, menu_book
        result["menu_tasks"] = menu_book.overview(connection, user.org_id)
        result["document_tasks"] = event_review.tasks(connection, user.org_id) + compare_review.overview(connection, user.org_id)
        result["reassignments"] = [
            {"card_id": ev["card_id"], **ev["detail"], "at": ev["created_at"]}
            for ev in connection.execute(
                text(
                    "SELECT card_id,detail,created_at FROM events WHERE org_id=:org AND action='reassigned' "
                    "AND card_id IS NOT NULL AND detail->>'to' IS NOT NULL ORDER BY id"
                ),
                {"org": user.org_id},
            ).mappings()
        ]
        result["eval"] = [
            dict(row)
            for row in connection.execute(
                text("""
            SELECT suite,requested_model,returned_model,passed,total,started_at FROM eval_runs ORDER BY started_at DESC,id DESC LIMIT 20
        """)
            ).mappings()
        ]
        return result
