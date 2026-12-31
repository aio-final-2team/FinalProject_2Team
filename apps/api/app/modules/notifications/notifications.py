"""요청 이력과 같은 트랜잭션에서 앱 안 알림을 저장해요. 발송은 워커에서 해요."""

from sqlalchemy import text

from app.api.labels import PARENT_LABELS, parent_label
from app.core.care import unregistered_pickup_key
from app.core.constants import (CARE_REQUEST_TYPES, CARE_MESSAGE_NOTICE, CARE_UPDATED_NOTICE, DIRECTOR_NOTE_NOTICE,
                                care_done_body, care_report_body, care_undone_body, consultation_booking_body, notification_title,
                                rejection_body, unregistered_pickup_notice_body)
from app.core.schedule import IMMEDIATE_KINDS, KST, deliver_after
from app.modules.notifications import audit



def enqueue(connection, event, req, recipient_id, kind, body=None, *, dedupe_key=None, subject_id=None,
            subject_type="daily_note"):
    org_id = req["org_id"] if req else event["org_id"]
    recipient = connection.execute(text("SELECT role FROM users WHERE id=:id AND org_id=:org"),
                                   {"id": recipient_id, "org": org_id}).mappings().one_or_none()
    if recipient is None:
        return
    created = connection.execute(text("""
        INSERT INTO notifications (org_id,recipient_id,request_id,card_id,kind,title,body,dedupe_key,deliver_after,
                                   subject_type,subject_id)
        VALUES (:org,:recipient,:request,:card,:kind,:title,:body,:key,:deliver,
                CASE WHEN CAST(:subject AS uuid) IS NULL THEN NULL ELSE :subject_type END,:subject)
        ON CONFLICT (dedupe_key) DO NOTHING RETURNING id,org_id,deliver_after
    """), {"org": org_id, "recipient": recipient_id, "request": req["id"] if req else None, "card": event["card_id"],
           "kind": kind, "title": notification_title(kind, req.get("type") if req else None,
                                                     rescheduled=event.get("detail", {}).get("rescheduled", False)), "body": body,
           "key": dedupe_key or f"event:{event['id']}:{recipient_id}", "subject": subject_id, "subject_type": subject_type,
           "deliver": event["created_at"] if kind in IMMEDIATE_KINDS else deliver_after(
                                    event["created_at"], recipient["role"], req["risk_level"] if req else None,
                                    req["risk_category"] if req else None, request_type=req.get("type") if req else None,
                                    user_id=recipient_id, connection=connection)}).mappings().one_or_none()
    audit.deferred(connection, created, event["created_at"])


def followup_event(conn, req, source, *, retry=False):
    # 보통 분류 중 쌓인 글은 접수를 다시 연 이력으로 묶는다. 안내로 수신이 끝났으면 그 뒤 글이 기준이다.
    event = conn.execute(text("""
        SELECT e.id,e.created_at,e.action,e.to_status,m.id AS added_id,m.created_at AS added_at
        FROM events m JOIN events e ON e.org_id=m.org_id AND e.request_id=m.request_id AND e.id<=m.id
        WHERE m.org_id=:org AND m.request_id=:rid AND m.action='message_added' AND m.detail->>'message_id'=:mid
          AND e.to_status <> 'classified'
        ORDER BY e.id DESC LIMIT 1
    """), dict(org=req["org_id"], rid=req["id"], mid=str(source["input_version"]))).mappings().first()
    if not event:
        return
    if event["action"] == "message_added" and event["to_status"] == "received":
        return event
    # 검토 중의 일반 추가 글은 접수 때 바로 알린다. 그때 수신자가 없었던 경우에만 복구한다.
    if ((event["action"] == "classified" and event["to_status"] == "awaiting_review")
            or (retry and event["to_status"] in ("awaiting_review", "needs_info"))):
        return dict(id=event["added_id"], created_at=event["added_at"])


def _followup_cards(connection, *, org_id=None, card_id=None):
    # 복구 목록과 접수 잠금 안의 재확인에서 같은 순서로 현재 카드 담당을 고른다.
    scope = "" if card_id is None else """
          AND r.org_id=:org AND (r.incident_id,r.input_version) IN (
              SELECT incident_id,input_version FROM agent_reviews WHERE org_id=:org AND card_id=:card)
    """
    return connection.execute(text(f"""
        SELECT DISTINCT ON (r.org_id,r.incident_id,r.input_version)
          r.org_id,r.dispatch_id,r.card_id,r.incident_id,r.input_version,c.assignee_id
        FROM agent_reviews r JOIN agent_dispatch d ON (d.org_id,d.id)=(r.org_id,r.dispatch_id)
        JOIN cards c ON (c.org_id,c.id,c.request_id)=(r.org_id,r.card_id,r.incident_id)
        JOIN events m ON m.org_id=r.org_id AND m.request_id=r.incident_id AND m.action='message_added'
          AND m.detail->>'message_id'=r.input_version::text
        WHERE d.source_kind='request'
          AND r.card_id IS NOT NULL AND r.kind<>'director_report' AND r.status IN ('unassigned','pending')
          AND c.status IN ('unassigned','pending')
          AND NOT EXISTS (
              SELECT FROM agent_dispatch s WHERE s.org_id=r.org_id AND s.incident_id=r.incident_id
                AND s.input_version=r.input_version AND s.status IN ('open','escalated'))
          {scope}
        ORDER BY r.org_id,r.incident_id,r.input_version,c.assignee_id IS NULL,r.seq,r.created_at,r.id
    """), dict(org=org_id, card=card_id)).all()


def missing_followups(connection):
    """추가 글 중 아직 알리지 못한 판마다 현재 담당이 있는 열린 카드를 우선 찾는다."""
    pending = []
    for row in _followup_cards(connection):
        req = dict(org_id=row.org_id, id=row.incident_id)
        event = followup_event(connection, req, dict(input_version=row.input_version), retry=True)
        card = dict(id=row.card_id, assignee_id=row.assignee_id)
        recipient = _followup_recipient(connection, req, card)
        if event and recipient and not _followup_notified(connection, req, event, card, recipient):
            pending.append(row)
    return pending


def _followup_notified(connection, req, event, card, recipient):
    # 같은 수신자에게는 한 번만, 같은 카드로 이미 알린 글은 재배정 알림으로 이어 간다.
    # 다른 수신자와 형제 카드의 알림은 현재 담당에게 필요한 알림을 대신하지 않는다.
    return connection.scalar(text("""
        SELECT EXISTS (SELECT FROM notifications WHERE org_id=:org AND request_id=:rid
          AND kind='parent_message' AND dedupe_key='event:'||:event||':'||recipient_id
          AND (card_id=:card OR recipient_id=:recipient))
    """), dict(org=req["org_id"], rid=req["id"], event=event["id"], card=card["id"], recipient=recipient))


def _followup_recipient(connection, req, card, *, lock=False):
    return connection.scalar(text("""
        SELECT id FROM users WHERE org_id=:org AND is_active AND
          ((CAST(:teacher AS uuid) IS NULL AND role='director') OR (id=:teacher AND role IN ('teacher','director')))
        ORDER BY id LIMIT 1
    """ + (" FOR SHARE" if lock else "")), dict(org=req["org_id"], teacher=card["assignee_id"]))


def enqueue_missing_followup(connection, event, req, card):
    # 접수 잠금 안에서 형제 카드까지 다시 고른다. 목록 뒤 다른 카드를 재배정했을 수도 있다.
    for row in _followup_cards(connection, org_id=req["org_id"], card_id=card["id"]):
        card = dict(id=row.card_id, assignee_id=row.assignee_id)
        recipient = _followup_recipient(connection, req, card, lock=True)
        if recipient and not _followup_notified(connection, req, event, card, recipient):
            enqueue(connection, dict(event, card_id=card["id"]), req, recipient, "parent_message")


def notify_event(connection, event, req, card):
    if event["detail"].get("record_only"):
        return
    if event["action"] == "reassigned":
        enqueue(connection, event, req, (card or req)["assignee_id"], "reassigned")
        return
    if req is None:
        if card and card["kind"] == "rule_proposal" and event["action"] == "created":
            enqueue(connection, event, None, card["assignee_id"], "new_card")
        return
    to, action = event["to_status"], event["action"]
    if action == "instructed" and to is None:  # 원장이 말만 남긴 글이에요. 말의 내용은 알림에 싣지 않아요.
        teacher = req["assignee_id"] if card["kind"] == "director_report" else card["assignee_id"]
        if teacher and teacher != event["actor_id"]:
            enqueue(connection, event, req, teacher, "new_card", DIRECTOR_NOTE_NOTICE)
        return
    if req.get("type") == "consultation" and action == "cancelled":
        # 상담 취소는 상태 알림(반려·정보 요청)과 겹치지 않게 취소 알림 하나만 보내요.
        from app.modules.consultations import cancellation

        cancellation.notify(connection, event, req)
        return
    if req.get("type") == "consultation" and (
        (action == "created" and card and card["kind"] == "consult_slots" and not card["assignee_id"])
        or (action == "info_requested" and "preferred_times" in event["detail"])
    ):
        recipient = card["assignee_id"] or connection.scalar(text(
            "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
            {"org": req["org_id"]})
        enqueue(connection, event, req, recipient,
                "parent_message" if "preferred_times" in event["detail"] else "new_card",
                event["detail"].get("preferred_times"))
        return
    if req.get("type") in CARE_REQUEST_TYPES:
        if event["detail"].get("copied"):  # 여러 날로 나눈 요청은 첫날 알림 하나면 돼요
            return
        if action == "cancelled":
            recipient = req["assignee_id"] or connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            enqueue(connection, event, req, recipient, "cancelled")
        elif event["detail"].get("care_decision") == "reject":
            enqueue(connection, event, req, req["requester_id"], "care_rejected", event["detail"]["reason_text"])
        elif event["detail"].get("care_decision") == "undo":
            # 완료 알림을 받은 보호자가 약을 먹었거나 아이가 인계된 줄 알지 않게 바로 알려요.
            enqueue(connection, event, req, req["requester_id"], "care_undone",
                    care_undone_body(req["type"], event["detail"]["reason_text"],
                                     actual_time=event["detail"].get("undone_actual_time"), actual_at=event["detail"].get("undone_actual_at"), at=event["created_at"]))
        elif event["detail"].get("unregistered_pickup"):
            director = connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            enqueue(connection, event, req, director, "care_requested",
                    unregistered_pickup_notice_body(event["detail"].get("pickup_check")),
                    dedupe_key=unregistered_pickup_key(req["id"], event["detail"].get("pickup_snapshot", {})))
        elif action == "escalated" and card and card["kind"] == "director_report":
            director = connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            urgent = req["urgency"] == "urgent"
            # 돌봄 접수에는 위험 등급을 저장하지 않는다. 긴급이면 종류를 몰라도 아이 안전으로 보고 바로 보낸다.
            source = dict(req, risk_level="urgent", risk_category="child_safety") if urgent else req
            enqueue(connection, event, source, director, "director_report", care_report_body(req["type"], urgent),
                    dedupe_key=f"care_report:{req['id']}:{'urgent' if urgent else 'check'}")
        elif event["detail"].get("care_message") or action == "care_updated":
            recipient = req["assignee_id"] or connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            enqueue(connection, event, req, recipient, "care_requested",
                    CARE_UPDATED_NOTICE if action == "care_updated" else CARE_MESSAGE_NOTICE)
        elif action == "created" and to == "received":
            recipient = req["assignee_id"] or connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            enqueue(connection, event, req, recipient, "care_requested")
        elif event["detail"].get("care_decision") in ("confirm", "complete"):
            enqueue(connection, event, req, req["requester_id"],
                    "care_confirmed" if to == "assigned" else "completed",
                    care_done_body(parent_label(to, req["type"], req["assignee_id"]),
                                   req.get("care_date") or req["created_at"].astimezone(KST).date(), event["created_at"],
                                   actual_time=event["detail"].get("actual_time"), actual_at=event["detail"].get("actual_at")))
        return
    if action == "message_added":
        from app.modules.orchestration import store

        if store.started_design(connection, "request", req["id"]) == "a":
            if req["status"] not in ("awaiting_review", "on_hold", "escalated", "needs_info", "sent_or_booked"):
                return
            # 새 입력의 담당은 접수 주인이 이미 정했다. 옛 카드의 담당을 다시 고르지 않는다.
            if not req["assignee_id"]:
                return  # 미배정 알림은 새 카드가 생긴 뒤 기존 복구가 원장에게 연결한다.
            card_id = connection.scalar(text("""
                SELECT id FROM cards WHERE org_id=:org AND request_id=:id AND assignee_id=:teacher
                  AND status NOT IN ('done','rejected') ORDER BY created_at,id LIMIT 1
            """), dict(org=req["org_id"], id=req["id"], teacher=req["assignee_id"]))
            if card_id is None and req["status"] == "awaiting_review" and req.get("intent") == "notice":
                return
            recipients = {req["assignee_id"]: card_id}
        elif req["type"] == "consultation" and req["status"] in ("needs_info", "sent_or_booked"):
            recipients = {req["assignee_id"]: None} if req["assignee_id"] else {}
        elif req["status"] in ("awaiting_review", "on_hold", "escalated", "needs_info"):
            recipients = {row["assignee_id"]: row["id"] for row in connection.execute(text("""
                SELECT id,assignee_id FROM cards WHERE request_id=:id AND org_id=:org
                  AND status NOT IN ('done','rejected') AND assignee_id IS NOT NULL
                ORDER BY created_at,id
            """), {"id": req["id"], "org": req["org_id"]}).mappings()}
        else:
            return
        if not recipients:
            # A 안내에는 회신 카드가 없다. 다음 글의 카드가 정해질 때까지 원장 대체 알림을 미룬다.
            if req["status"] == "awaiting_review" and req.get("intent") == "notice":
                if store.started_design(connection, "request", req["id"]) == "a":
                    return
            director = connection.scalar(text(
                "SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1"),
                {"org": req["org_id"]})
            recipients = {director: None}
        for recipient, card_id in recipients.items():
            enqueue(connection, {**event, "card_id": card_id}, req, recipient, "parent_message")
        return
    parent_kinds = {"needs_info": "needs_info", "on_hold": "on_hold", "sent_or_booked": "sent_or_booked",
                    "rejected": "rejected"}
    if to == "completed" and req["type"] == "complaint":
        enqueue(connection, event, req, req["requester_id"], "completed")
    elif to in parent_kinds:
        kind = parent_kinds[to]
        by_hand = action == "sent" and card and any(r["purpose"] == "manual" for r in card.get("links") or ())
        body = parent_label(to, req["type"], req["assignee_id"], req["parent_confirmed_at"], consult_question="sent" if by_hand else action == "sent")
        if to == "sent_or_booked" and req["type"] == "consultation":
            booking = connection.execute(text("""
                SELECT lower(period) AS start,upper(period) AS end,mode FROM consultation_bookings
                WHERE request_id=:id AND org_id=:org AND status='confirmed'
            """), {"id": req["id"], "org": req["org_id"]}).mappings().one_or_none()
            # 예약 없이 글로 답한 상담(예전 인계 카드)은 일반 회신 알림으로 보내요.
            if booking:
                kind = "consultation_booked"
                body = consultation_booking_body(**booking)
        if to == "on_hold":
            body += f" · 예정일 {card['hold_until']}"
        if action == "dismissed":
            body = rejection_body(event["detail"].get("reason_code"), event["detail"].get("reason_text"))
        enqueue(connection, event, req, req["requester_id"], kind, body)
    elif action == "sent":  # 확정한 상담에 답했어요. 예약은 그대로라 예약 알림을 다시 보내지 않아요
        enqueue(connection, event, req, req["requester_id"], "sent_or_booked", PARENT_LABELS["sent_or_booked"])
    if action == "escalated":
        director = connection.scalar(text("""
            SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
        """), {"org": req["org_id"]})
        if req["risk_level"] in ("urgent", "uncertain"):
            kind = "urgent_complaint" if req["risk_level"] == "urgent" else "uncertain_complaint"
            for recipient in {req["assignee_id"], director}:
                enqueue(connection, event, req, recipient, kind)
        else:
            enqueue(connection, event, req, director, "director_report")
    elif action == "parent_confirmed":
        enqueue(connection, event, req, req["assignee_id"], "parent_confirmed")
    elif action == "slot_hold_expired":
        enqueue(connection, event, req, card["assignee_id"], "slot_hold_expired")
    elif (action == "risk_reclassified" and event["from_status"] == "escalated"
          and to == "awaiting_review" and req["risk_level"] == "normal"):
        reply = connection.execute(text("""
            SELECT id,assignee_id FROM cards WHERE request_id=:id AND kind='reply_draft'
              AND status IN ('pending','in_review') ORDER BY created_at DESC,id DESC LIMIT 1
        """), {"id": req["id"]}).mappings().one_or_none()
        if reply:
            # 재분류 이력의 보고 카드 연결은 두고 알림은 담임 회신 카드로 보내요.
            enqueue(connection, {**event, "card_id": reply["id"]}, req, reply["assignee_id"], "new_card")
    elif (to == "awaiting_review" and action != "risk_reclassified") or (action == "instructed" and to is None):
        automatic = action == "resumed" and event["detail"].get("automatic")
        if action != "resumed" or automatic:
            recipient = card["assignee_id"] if card else req["assignee_id"]
            if card and card["status"] == "unassigned" and recipient is None:
                recipient = connection.scalar(text("""
                    SELECT id FROM users WHERE org_id=:org AND role='director' AND is_active ORDER BY id LIMIT 1
                """), {"org": req["org_id"]})
            enqueue(connection, event, req, recipient,
                    "hold_resumed" if automatic else "new_card")


# 예약 뒤에 담임이 바뀌어도 발송·목록·읽음에서 같은 반 범위를 확인한다.
# 아이가 둘 이상인 집에서 어느 아이 소식인지 앱 안 목록에만 보여 줘요. 폰 푸시 글에는 넣지 않아요(push.py).
CHILD_ID = """coalesce(
    (SELECT r.child_id FROM requests r WHERE (r.id,r.org_id)=(n.request_id,n.org_id)),
    (SELECT d.child_id FROM daily_notes d WHERE n.subject_type='daily_note' AND (d.id,d.org_id)=(n.subject_id,n.org_id)),
    CASE WHEN n.subject_type='child' THEN n.subject_id END)"""
CALENDAR_ACCESS = """(n.dedupe_key NOT LIKE 'calendar:%' OR EXISTS (
    SELECT 1 FROM users t LEFT JOIN classroom_staff s ON (s.org_id,s.user_id)=(t.org_id,t.id)
      AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE) AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)
    WHERE (t.org_id,t.id)=(n.org_id,n.recipient_id) AND t.is_active AND t.role='teacher'
      AND string_to_array(split_part(n.dedupe_key,':',2),',') && ARRAY['all',s.classroom_id::text]))"""
# 선생님의 요청 알림은 지금 그 요청을 볼 수 있을 때만 남아요(scope.request_visible과 같은 조건).
REQUEST_ACCESS = """(n.request_id IS NULL
    OR NOT EXISTS (SELECT 1 FROM users t WHERE (t.org_id,t.id)=(n.org_id,n.recipient_id) AND t.role='teacher')
    OR EXISTS (SELECT 1 FROM cards k WHERE (k.org_id,k.request_id,k.assignee_id)=(n.org_id,n.request_id,n.recipient_id))
    OR EXISTS (SELECT 1 FROM requests q JOIN classroom_staff s ON (s.org_id,s.classroom_id)=(q.org_id,q.classroom_id)
      WHERE (q.org_id,q.id)=(n.org_id,n.request_id) AND s.user_id=n.recipient_id
        AND (s.valid_from IS NULL OR s.valid_from<=CURRENT_DATE) AND (s.valid_to IS NULL OR s.valid_to>=CURRENT_DATE)))"""


def _failed_photo_dates(connection, user, rows):
    """사진 정리 실패 알림의 활동 날짜예요. 알림 키 전체가 같은 이력에서만 읽고, 알림 글에서 찾지 않아요."""
    keys = [row['dedupe_key'] for row in rows if row['kind'] == 'class_photo_failed']
    return dict(connection.execute(text("""
        SELECT key,taken_on FROM (SELECT 'event:'||id||':'||CAST(:user AS text) AS key,detail->>'taken_on' AS taken_on
            FROM events WHERE org_id=:org AND action='class_photo_failed') e WHERE key=ANY(:keys)
    """), {'org': user.org_id, 'user': str(user.id), 'keys': keys}).tuples().all()) if keys else {}


def listing(user, page, size, sort):
    from app.core.db import transaction
    from app.modules.notifications.targets import Batch, enrich
    with transaction() as connection:
        # 발송·재시도 상태와 별개로 노출은 기존 계약의 deliver_after를 기준으로 해요.
        rows = [dict(row) for row in connection.execute(text(f'''
            SELECT n.*,{CHILD_ID} AS child_id FROM notifications n
            WHERE n.org_id=:org AND n.recipient_id=:user AND n.deliver_after<=now()
              AND {CALENDAR_ACCESS} AND {REQUEST_ACCESS}
            ORDER BY n.created_at,n.id
        '''), {'org': user.org_id, 'user': user.id}).mappings()]
        if sort.startswith('-'):
            rows.reverse()
        items = rows[(page-1)*size:page*size]
        # 담임 기간이 끝났거나 카드를 넘긴 선생님에게 옛 알림으로 보호자 글·아이 이름이 보이지 않게, 지금 볼 수 있는 것만 채워요.
        batch = Batch(connection, user, items)
        seen = {key: req for key, req in batch.data['requests'].items() if batch.request_visible(req)}
        children = batch.data['children']
        known = {child['id'] for child in batch.children}
        photo_dates = _failed_photo_dates(connection, user, items)
        for row in items:
            req, child = seen.get(row['request_id'], {}), row.pop('child_id')
            # 요청에 매인 알림은 그 요청을, 알림장·사진 알림은 그 아이를 볼 수 있어야 이름이 보여요.
            shown = child in children and (bool(req) if row['request_id'] else child in known)
            row.update(request_type=req.get('type'), request_title=req.get('title'),
                       child_name=children[child]['display_name'] if shown else None,
                       photo_date=photo_dates.get(row['dedupe_key']))
        return {'items': enrich(connection, user, items, batch=batch), 'total': len(rows), 'page': page, 'size': size}


def read(user, notification_id):
    from app.core.db import transaction
    from app.core import scope
    with transaction() as connection:
        row = connection.execute(text(f'''
            UPDATE notifications n SET read_at=coalesce(read_at,clock_timestamp())
            WHERE id=:id AND org_id=:org AND recipient_id=:user AND deliver_after<=now()
              AND {CALENDAR_ACCESS} AND {REQUEST_ACCESS} RETURNING *
        '''), {'id': notification_id, 'org': user.org_id, 'user': user.id}).mappings().one_or_none()
        if row is None:
            scope._checked(user, None, False, "notification", notification_id)
        from app.modules.notifications.targets import enrich
        return enrich(connection, user, [dict(row)])[0]
