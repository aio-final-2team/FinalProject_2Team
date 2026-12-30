"""원 일정 장부(org_events)의 읽기와 쓰기. 달력·쉬는 날·모임 후보·교사 알림이 모두 여기서만 읽는다."""

import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import text

from app.core import config, scope
from app.core.calendar import (check_closed_day, check_confirmed_change, check_event_change, check_replaced, confirmed_item, disputed,
                               event_changed, items, meeting_days, reminders)
from app.core.db import transaction
from app.core.errors import ApiError
from app.core.schedule import KST
from app.modules.notifications import settings

EVENTS = """SELECT e.id,e.org_id,e.title,e.date,e.end_date,e.closed,e.kind,e.status,e.occasion,e.evidence,
    e.document_id,coalesce(d.display_title,d.title) AS document_title,d.doc_type,d.effective_from,d.visibility,d.source,
    (SELECT c.location FROM document_chunks c WHERE (c.document_id,c.org_id)=(d.id,d.org_id)
        AND c.chunk_index=CAST(e.evidence->>'chunk' AS integer)) AS location,
    ARRAY(SELECT dc.classroom_id FROM document_classrooms dc WHERE (dc.document_id,dc.org_id)=(d.id,d.org_id)) AS classroom_ids
    FROM org_events e JOIN documents d ON (d.id,d.org_id)=(e.document_id,e.org_id) WHERE e.org_id=:org"""
READ = ("pending", "confirmed")  # unread는 확인 화면에서만, replaced는 어디서도 읽지 않는다


def lock(connection, org):
    """한 원의 일정을 바꾸는 일은 차례로 한다. 자료·엇갈림 줄을 잠그기 전에 이것부터 잡아 서로 기다리지 않게 한다."""
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": f"calendar:{org}"})


def events(connection, org, statuses=("confirmed",)):
    """사용 중인 자료의 일정이에요. 새 판으로 바뀐 옛 자료의 일정은 carry_events가 옮긴 것만 남아요."""
    return [dict(r) for r in connection.execute(text(
        EVENTS + " AND d.status='active' AND e.status=ANY(:statuses) ORDER BY e.date,d.created_at,e.id"),
        {"org": org, "statuses": list(statuses)}).mappings()]


def ledger(connection, org):
    """(확인 전까지 담은 일정, 아직 고르지 않은 엇갈림)."""
    from app.modules.documents.compare_review import unsettled

    return events(connection, org, READ), unsettled(connection, org)


def closed_spans(connection, org, *, unconfirmed=False):
    """원 쉬는 날 판단(schedule.school_day)에 넘길 휴원·방학 기간이에요. 기본은 확인한 것만이에요."""
    return [(e["date"], e["end_date"]) for e in events(connection, org, READ if unconfirmed else ("confirmed",)) if e["closed"]]


def sync_reminders(connection, org):
    """일정이 바뀔 때마다 교사 알림 예약을 장부와 맞춘다."""
    if config.settings.agent_design != "a":
        return
    now = datetime.now(KST)
    teachers = connection.execute(text("""
        SELECT u.id, coalesce(json_agg(json_build_object('id',s.classroom_id))
            FILTER (WHERE s.classroom_id IS NOT NULL),'[]') AS classrooms
        FROM users u LEFT JOIN classroom_staff s ON (s.user_id,s.org_id)=(u.id,u.org_id)
          AND (s.valid_from IS NULL OR s.valid_from<=:today) AND (s.valid_to IS NULL OR s.valid_to>=:today)
        WHERE u.org_id=:org AND u.is_active AND u.role='teacher' GROUP BY u.id
    """), dict(org=org, today=now.date())).mappings()
    rows, checks = ledger(connection, org)
    plan = reminders(rows, teachers, now, connection=connection, lookup=settings.get, checks=checks)
    # held도 목록에는 보인다. 사라진 예약만 지우고 발송 이력과 그대로인 행의 ID·재시도는 보존한다.
    connection.execute(text("""
        DELETE FROM notifications WHERE org_id=:org AND status='pending' AND dedupe_key LIKE 'calendar:%'
          AND NOT (dedupe_key=ANY(:keys))
    """), dict(org=org, keys=list(plan)))
    if plan:
        connection.execute(text("""
            INSERT INTO notifications(org_id,recipient_id,kind,title,body,dedupe_key,deliver_after,next_attempt_at)
            VALUES (:org,:recipient_id,:kind,:title,:body,:dedupe_key,:deliver_after,:deliver_after)
            ON CONFLICT (dedupe_key) DO NOTHING
        """), [dict(row, org=org) for row in plan.values()])


def carry_events(connection, org, old, new, *, rooms=()):
    """'바꾸기'로 새 판이 들어오면 확인한 일정을 바로 새 판으로 옮겨 효력이 끊기지 않게 한다. 새 판의 줄은 일정 읽기가 찾는다.
    쉬는 날은 원 전체 자료에만 남는다."""
    connection.execute(text("""
        UPDATE org_events SET document_id=:new,
            evidence=jsonb_strip_nulls(jsonb_build_object('carried',true,'quote',evidence->'quote'))
        WHERE org_id=:org AND document_id=:old AND status='confirmed' AND NOT (closed AND :rooms)
    """), {"org": org, "old": old, "new": new, "rooms": bool(rooms)})


def settle(connection, org, check):
    """사람이 고른 엇갈림을 장부에 옮긴다. 고른 날은 고른 사람이 확인한 일정이 되고, 맞지 않다고 한 날은 더 읽지 않는다.
    더 읽지 않게 된 줄을 고르기 전 모습 그대로 돌려준다."""
    rows = events(connection, org, READ)
    sides = {side: {key for key in disputed(rows, [dict(check, facts=[f for f in check["facts"] if f["side"] == side])])}
             for side in ("new", "old")}
    by_id = {e["id"]: e for e in rows}
    span = lambda key: (by_id[key]["date"], by_id[key]["end_date"])  # noqa: E731
    if check["choice"] == "both":
        won, lost = sides["new"] | sides["old"], set()
        connection.execute(text("UPDATE org_events SET occasion=:new WHERE org_id=:org AND id=ANY(:ids)"),
                           {"org": org, "new": check["id"], "ids": list(sides["new"] - sides["old"])})
    else:
        won, other = sides[check["choice"]], sides["old" if check["choice"] == "new" else "new"]
        lost = {key for key in other if span(key) not in set(map(span, won))}
        if not lost:  # 시간·장소처럼 날이 아닌 것을 골랐다
            return []
    args = {"org": org, "user": check["resolved_by"], "at": check["resolved_at"]}
    connection.execute(text("""
        UPDATE org_events SET status='replaced',confirmed_by=:user,confirmed_at=:at WHERE org_id=:org AND id=ANY(:ids)
    """), dict(args, ids=list(lost)))
    # 같은 이름으로 이미 확인한 줄이 있으면 그 줄이 효력을 가진다
    connection.execute(text("""
        UPDATE org_events e SET status='confirmed',confirmed_by=:user,confirmed_at=:at
        WHERE e.org_id=:org AND e.id=ANY(:ids) AND e.status='pending'
          AND e.id=(SELECT s.id FROM org_events s WHERE (s.org_id,s.document_id,s.date,s.title)=(e.org_id,e.document_id,e.date,e.title)
                    AND s.status IN ('pending','confirmed') ORDER BY s.status,s.id LIMIT 1)
    """), dict(args, ids=list(won)))
    if check["choice"] in ("new", "old") and won:
        occasions = sorted({str(by_id[key]["occasion"]) for key in won if by_id[key].get("occasion")})
        if occasions:
            patch = {"occasions": occasions, **({"occasion": occasions[0]} if len(occasions) == 1 else {})}
            connection.execute(text("""
                UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0}',(conflicts->0)||CAST(:patch AS jsonb))
                WHERE org_id=:org AND id=:id
            """), dict(org=org, id=check["id"], patch=json.dumps(patch)))
    return [by_id[key] for key in lost]


def listing(user, start, end):
    with transaction() as connection:
        rows, checks = ledger(connection, user.org_id)
        return items(user, rows, start, end, checks)


def meeting_events(user, start, end):
    with transaction() as connection:
        rows, checks = ledger(connection, user.org_id)
    return [e for e in meeting_days(user, rows, checks) if e["date"] <= end and (e["end_date"] or e["date"]) >= start]


def _choose_first(connection, user, row, checks):
    """다른 자료와 엇갈린 일정을 달력에서 확인하면 그쪽을 고른 것이다. 고를 수 없는 사람이면 원장이 먼저 고른다."""
    from app.modules.documents import compare_review

    check = next((c for c in checks if row["id"] in disputed([row], [c])), None)
    if check is None:
        return
    if not compare_review.may_choose(connection, user, check):
        raise ApiError(403, "FORBIDDEN_ROLE", "다른 자료와 날짜가 다르게 적혀 있어요. 원장님이 맞는 쪽을 먼저 골라요.")
    side = next(f["side"] for f in check["facts"] if disputed([row], [dict(check, facts=[f])]))
    compare_review.resolve(connection, user, row["document_id"], check, side)


def confirm(user, body):
    """선생님·원장이 자료를 보고 일정을 확인해요. 같은 자료·날짜·이름이면 끝날·쉬는 날만 고쳐요.
    replaces가 있으면 그 일정(확인 전 줄도 돼요)을 새 값으로 바꾸는 것까지 한 트랜잭션이라, 중간에 멈춰도 두 날짜로 남지 않아요."""
    from app.modules.documents.ingest import in_scope

    document = in_scope(user, body["document_id"])
    if document["status"] != "active":
        raise ApiError(422, "VALIDATION_FAILED", "사용 중인 자료로만 확인할 수 있어요.", field="document_id")
    if document["classroom_ids"] and body["closed"]:
        # 쉬는 날은 원 전체가 쉬는 날이라 원 전체 자료로만 정해요. 반 자료로 정하면 다른 반 상담 후보·등원일까지 빠져요.
        raise ApiError(422, "VALIDATION_FAILED", "쉬는 날은 원 전체 자료로만 정할 수 있어요.", field="closed")
    before = body.get("replaces")
    values = {k: v for k, v in body.items() if k not in ("replaces", "kind")} | {"org": user.org_id, "user": user.id}

    def one(more, **params):
        return connection.execute(text(EVENTS + more + " ORDER BY e.status,e.id LIMIT 1 FOR UPDATE OF e"),
                                  values | params).mappings().one_or_none()

    with transaction() as connection:
        # 같은 카드를 동시에 두 번 눌러도 뒤에 온 쪽은 앞이 끝난 모습을 봐요.
        lock(connection, user.org_id)
        here = " AND e.document_id=:document_id AND e.date=:date AND e.title=:title AND e.status<>'replaced'"
        old = before and one(" AND e.id=:id AND e.status<>'replaced'", id=before["event_id"])
        target = one(here + " AND e.status='confirmed'")
        read = one(here + " AND e.end_date IS NOT DISTINCT FROM :end_date AND e.status<>'confirmed'") or one(here + " AND e.status<>'confirmed'")
        if old and old["document_id"] != body["document_id"] and not (read and read["occasion"] == old["occasion"]):
            old = None  # 다른 자료의 다른 행사예요
        if old:
            check_confirmed_change(user, old, body, in_scope(user, old["document_id"])["classroom_ids"])
        if before and (done := check_replaced(before, old, target, body)):
            return confirmed_item(dict(done))
        check_confirmed_change(user, target, body, document["classroom_ids"])
        check_closed_day(user, body["closed"], *(e["closed"] for e in (target, old, read) if e and e["status"] != "unread"))
        _, checks = ledger(connection, user.org_id)
        chosen = target or read or old
        if chosen and chosen["status"] in READ:
            _choose_first(connection, user, dict(chosen), checks)
        # 확인 전 줄을 확인하면 그 줄이 그대로 확인한 일정이 돼요. 고친 값이면 고친 대로예요.
        row = target or read or (old if old and old["document_id"] == body["document_id"] else None)
        kind = body.get("kind") or ("period" if body["closed"] else row["kind"] if row else "event")
        values |= {"kind": "period" if body["closed"] else kind, "occasion": (old or row or {}).get("occasion")}
        if row:
            connection.execute(text("""
                UPDATE org_events SET title=:title,date=:date,end_date=:end_date,closed=:closed,kind=:kind,occasion=:occasion,
                    status='confirmed',confirmed_by=:user,confirmed_at=now(),evidence=evidence - 'carried' - 'reason' WHERE id=:id
            """), values | {"id": row["id"]})
            event_id = row["id"]
        else:
            event_id = connection.scalar(text("""
                INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,kind,occasion,confirmed_by)
                VALUES (:org,:document_id,:title,:date,:end_date,:closed,:kind,coalesce(CAST(:occasion AS uuid),gen_random_uuid()),:user)
                RETURNING id
            """), values)
        if old and old["id"] != event_id:
            connection.execute(text("DELETE FROM org_events WHERE id=:id AND org_id=:org"), {"id": old["id"], "org": user.org_id})
        if row:
            _settle_alike(connection, user, row, event_id, values["occasion"])
        from app.modules.documents import correction_jobs
        if old and old["status"] == "confirmed" and any(old[k] != body[k] for k in ("date", "end_date", "closed")):
            correction_jobs.changed(connection, user, old, body, event_id)
        saved = one(" AND e.id=:id", id=event_id)
        correction_jobs.reconfirmed(connection, user, body, saved["occasion"])
        sync_reminders(connection, user.org_id)
        return confirmed_item(dict(saved))


def _settle_alike(connection, user, row, event_id, occasion):
    """매주 하는 일은 원문이 한 줄이라 한 번 확인하면 남은 회도 확인된다. 한 자료에 날짜가 갈려 있던 행사는 정한 줄만 남는다."""
    args = {"org": user.org_id, "doc": row["document_id"], "id": event_id, "user": user.id, "occasion": occasion,
            "series": row["evidence"].get("series") if row["status"] == "pending" else None}
    connection.execute(text("""
        UPDATE org_events SET status='confirmed',confirmed_by=:user,confirmed_at=now()
        WHERE org_id=:org AND document_id=:doc AND status='pending' AND evidence->>'series'=CAST(:series AS text)
    """), args)
    connection.execute(text("""
        DELETE FROM org_events WHERE org_id=:org AND document_id=:doc AND status IN ('pending','unread') AND occasion=:occasion AND id<>:id
    """), args)


def remove(user, event_id, before=None):
    """확인한 일정을 지우거나, AI가 옮긴 확인 전 줄을 일정이 아니라고 뺀다. 확인한 일정을 내리는 것은 원장만 한다. 매주 하는 일의 확인 전 줄은 한꺼번에 빠진다."""
    from app.modules.documents.ingest import in_scope

    with transaction() as connection:
        event = connection.execute(text("SELECT document_id FROM org_events "
                                        "WHERE id=:id AND org_id=:org AND status<>'replaced'"),
                                   {"id": event_id, "org": user.org_id}).mappings().one_or_none()
    if event is None:
        scope._checked(user, None, False, "org_event", event_id)
    in_scope(user, event["document_id"])
    with transaction() as connection:
        lock(connection, user.org_id)
        now = connection.execute(text(EVENTS + " AND e.id=:id FOR UPDATE OF e"),
                                 {"org": user.org_id, "id": event_id}).mappings().one_or_none()
        if now is None:
            if before:
                scope._checked(user, None, False, "org_event", event_id)
            return
        check_closed_day(user, now["closed"] and now["status"] != "unread")
        if now["status"] == "confirmed":
            check_event_change(user, remove=True)
        if before and any(now[key] != value for key, value in before.items()):
            raise event_changed(now)
        connection.execute(text("""
            DELETE FROM org_events WHERE org_id=:org AND (id=:id OR (:open AND document_id=:doc AND status<>'confirmed'
              AND evidence->>'series'=CAST(:series AS text)))
        """), {"id": event_id, "org": user.org_id, "doc": now["document_id"], "open": now["status"] != "confirmed",
               "series": now["evidence"].get("series")})
        if now["status"] == "confirmed":
            from app.modules.documents import correction_jobs
            correction_jobs.removed(connection, user, now)
        sync_reminders(connection, user.org_id)


def insert(connection, org, document_id, rows):
    """AI가 옮기고 코드가 대조한 줄을 넣는다. 자료에서 이미 확인한 일정과 이름·날이 같으면 원문 자리만 이어 준다."""
    held = [e for e in events_of(connection, org, document_id) if e["status"] == "confirmed" and "chunk" not in e["evidence"]]
    occasions = {}
    for row in rows:
        match = next((e for e in held if row["status"] == "pending" and (row["date"], row["end_date"]) == (e["date"], e["end_date"])
                      and "".join(row["title"].split()) == "".join(e["title"].split())), None)
        values = dict(org=org, doc=document_id, evidence=json.dumps(row["evidence"], ensure_ascii=False),
                      occasion=uuid4() if row["key"] is None or "series" in row["evidence"]
                      else occasions.setdefault(row["key"], uuid4()),
                      **{key: row[key] for key in ("title", "date", "end_date", "closed", "kind", "status")})
        if match:
            held.remove(match)
            connection.execute(text("UPDATE org_events SET evidence=CAST(:evidence AS jsonb) WHERE id=:id"),
                               values | {"id": match["id"]})
        else:
            connection.execute(text("""
                INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,kind,status,occasion,evidence,confirmed_at)
                VALUES (:org,:doc,:title,:date,:end_date,:closed,:kind,:status,:occasion,CAST(:evidence AS jsonb),NULL)
            """), values)


def events_of(connection, org, document_id):
    """자료 한 판의 장부 줄 전부. 확인 화면과 일정 읽기만 쓴다."""
    return [dict(r) for r in connection.execute(text(
        EVENTS + " AND e.document_id=:doc AND e.status<>'replaced' ORDER BY e.date,e.id"),
        {"org": org, "doc": document_id}).mappings()]
