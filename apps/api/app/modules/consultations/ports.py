"""스케줄 조회 전용. 모델이 읽은 선호는 정렬에만 쓰고, 저장 명령에서는 해석하지 않는다."""

import json
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.consultations import slot_audit
from app.core.db import transaction
from app.core.constants import CONSULTATION_WINDOW_DAYS
from app.core.schedule import KST
from app.modules.consultations import slots
from app.modules.memories.memories import load_preferences
from app.modules.orchestration.interfaces import Scope


def _request(conn, org_id, scope, day, request_id):
    from app.modules.requests.ports import get_request, messages

    if scope.org_id != org_id or not scope.child_id or not scope.today <= day <= scope.today + timedelta(days=CONSULTATION_WINDOW_DAYS):
        raise PermissionError("상담 조회 범위 밖")
    req = get_request(conn, org_id, request_id)
    if ((req["classroom_id"], req["child_id"]) != (scope.classroom_id, scope.child_id)
            or (scope.guardian_id and req["requester_id"] != scope.guardian_id)
            or (req["assignee_id"] and req["assignee_id"] != scope.teacher_id)):
        raise PermissionError("상담 대상 불일치")
    parents = [m for m in messages(conn, org_id, request_id) if m["sender_role"] == "parent"]
    body = parents[-1]["body"] if parents else req["body"]
    return dict(req, wish_messages=parents), body


def read_wish(org_id: UUID, scope: Scope, day: date, request_id: UUID, wanted: str | None = None,
              fallback: dict | None = None) -> dict:
    """희망 시간을 AI로 읽는다. 기다리는 동안 DB를 붙잡지 않게 글만 꺼내고 연결을 돌려준 뒤에 부른다.

    wanted는 접수 때 뽑은 희망 시간 구절이다. 없을 때만 마지막 보호자 글 전체에서 읽는다.
    fallback은 기존 호출 인자다. 읽기 실패를 부분 해석으로 대신하지 않는다."""
    from app.modules.documents.ports import closed_spans

    with transaction() as conn:
        req, body = _request(conn, org_id, scope, day, request_id)
        source = wanted or body
        written = []
        for message in req.get("wish_messages", ()):
            # 원문 구절이 들어 있는 글의 시각만 싣고, 다른 상담·문의의 내용은 보내지 않아요.
            fragment = message["body"] if message["body"] in source else source if source in message["body"] else None
            if fragment:
                written.append(dict(text=slots.nameless(conn, req, fragment), written_on=message["created_at"]))
        body = slots.nameless(conn, req, source)
        closed = closed_spans(conn, org_id, unconfirmed=True)
    if not scope.teacher_id:
        return {}
    now = datetime.now(KST)
    return slots.settle_wish(slots.read_preference(body, now, fallback=fallback, closed=closed,
        written_on=req.get("created_at"), written_fragments=written), now.date(), closed) or {}


def offered_outside(conn: Connection, org_id: UUID, request_id: UUID) -> bool:
    return slot_audit.offered_outside(conn, org_id, request_id)


def consult_slots(conn: Connection, org_id: UUID, scope: Scope, day: date, request_id: UUID,
                  wish: dict | None = None) -> list[dict]:
    """wish는 read_wish로 읽어 둔 희망이다. 없으면 여기서 AI를 부르지 않고 규칙으로 읽는다."""
    req, body = _request(conn, org_id, scope, day, request_id)
    if not scope.teacher_id:
        return []
    if wish is None:
        wish = slots.fallback_preference(body, datetime.now(KST)) or {}
    return available(conn, org_id, req, scope.teacher_id, day, wish)


def available(conn, org_id, req, teacher, day, explicit):
    """읽어 둔 희망으로 그날의 후보를 조회한다."""
    from app.modules.cards.ports import get_card

    if explicit.get("invalid_date"):
        return []
    if req["org_id"] != org_id:
        raise PermissionError("다른 원의 상담")
    now = datetime.now(KST)
    # 날짜가 명시된 요청에 모델이 다른 날을 넘겨도 그날의 후보를 내지 않는다.
    if (day.isoformat() < explicit.get("date_from", day.isoformat())
            or day.isoformat() > explicit.get("date_to", day.isoformat())
            or (explicit.get("weekdays") and day.weekday() not in explicit["weekdays"])):
        return []
    preference = slots.preferred_or_memory(explicit, load_preferences(conn, org_id, req["requester_id"]))
    # shortcut: 09에 요청별 전체 카드 ID 일괄 조회가 생기면 아래 개별 조회를 대체한다.
    ids = conn.scalars(text("""
        SELECT DISTINCT card_id FROM consultation_slots WHERE org_id=:org
          AND period && tstzrange(:start,:end,'[)')
    """), {"org": org_id, "start": datetime.combine(day, datetime.min.time(), KST),
           "end": datetime.combine(day + timedelta(days=1), datetime.min.time(), KST)}).all()
    excluded = [cid for cid in ids if get_card(conn, org_id, cid)["request_id"] == req["id"]]
    rows = slots.find_consult_slots(conn, teacher, day, org_id=org_id, now=now, preference=preference,
                                    rules=slots.slot_rules(conn, org_id, teacher), exclude_cards=excluded,
                                    mode=req["consult_mode"])
    found = slot_audit.Candidates((dict(row, teacher_id=teacher) for row in rows), explicit, preference)
    if not explicit.keys() & {"date_from", "date_to"}:  # 희망한 날은 조회한 날짜로 이미 정해졌어요.
        found.wish.update(date_from=day.isoformat(), date_to=day.isoformat())
    return found


def consult_history(conn: Connection, org_id: UUID, scope: Scope) -> list[dict]:
    """담당 교사와 아이의 예약 최대 다섯 건. 비공개 기록·화상 주소는 노출하지 않는다."""
    from app.modules.requests.ports import consult_requests

    if scope.org_id != org_id or not scope.child_id or not scope.teacher_id:
        raise PermissionError("상담 이력 범위 밖")
    requests = [r["id"] for r in consult_requests(conn, org_id, scope)]
    return [dict(row) for row in conn.execute(text("""
        SELECT id,request_id,lower(period) AS start,upper(period) AS end,status,expected_end_at
        FROM consultation_bookings WHERE org_id=:org AND teacher_id=:teacher AND request_id=ANY(CAST(:ids AS uuid[]))
        ORDER BY lower(period) DESC,id LIMIT 5
    """), {"org": org_id, "teacher": scope.teacher_id, "ids": requests}).mappings()]


# 자료끼리 다르게 적힌 곳. 반이 비어 있는 event_checks 한 줄이고, 찾기와 고르기는 documents의 compare_*가 한다.
def open_document_check(conn, org_id, dispatch_id, key, facts, about):
    return dict(conn.execute(text("""
        INSERT INTO event_checks(org_id,dispatch_id,event_key,facts,conflicts,source_version)
        VALUES (:org,:dispatch,:key,CAST(:facts AS jsonb),CAST(:about AS jsonb),1) RETURNING id,facts,choice
    """), dict(org=org_id, dispatch=dispatch_id, key=key, facts=json.dumps(facts, ensure_ascii=False),
               about=json.dumps([about], ensure_ascii=False))).mappings().one())


def add_document_lines(conn, check_id, facts):
    conn.execute(text("UPDATE event_checks SET facts=CAST(:facts AS jsonb) WHERE id=:id AND classroom_id IS NULL"),
                 dict(id=check_id, facts=json.dumps(facts, ensure_ascii=False)))


def choose_document_check(conn, check_id, choice, user_id):
    return conn.execute(text("""
        UPDATE event_checks SET choice=:choice,resolved_at=clock_timestamp(),resolved_by=:user
        WHERE id=:id AND classroom_id IS NULL AND choice IS NULL RETURNING resolved_by,resolved_at
    """), dict(id=check_id, choice=choice, user=user_id)).one()


def document_notice(conn, org, check, notice):
    """호출자는 그 줄의 잠금을 쥔다. 먼저 저장한 정정 글을 다음 반도 그대로 쓴다."""
    about = dict(check["conflicts"][0])
    about.setdefault("notice", notice)
    conn.execute(text("UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0}',CAST(:about AS jsonb)) WHERE org_id=:org AND id=:id"),
                 dict(org=org, id=check["id"], about=json.dumps(about, ensure_ascii=False)))
    return about["notice"]


def patch_document_check(conn, org_id, check_id, patch):
    """호출자가 잠근 자료 엇갈림 행의 conflicts[0]에 키를 합친다."""
    conn.execute(text("""
        UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0}',(conflicts->0)||CAST(:patch AS jsonb))
        WHERE org_id=:org AND id=:id
    """), dict(org=org_id, id=check_id, patch=json.dumps(patch, ensure_ascii=False)))


def cancel_document_checks(conn, org_id, check_ids):
    """호출자가 잠근 자료 엇갈림 행들에 cancelled=true를 기록한다."""
    if not check_ids:
        return
    conn.execute(text("""
        UPDATE event_checks SET conflicts=jsonb_set(conflicts,'{0,cancelled}','true'::jsonb)
        WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))
    """), dict(org=org_id, ids=list(check_ids)))
