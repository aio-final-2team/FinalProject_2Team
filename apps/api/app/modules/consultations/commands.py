"""호출자가 연 트랜잭션에서 접수 → 배정 → 카드 → 시간 자원 순으로 잠근다."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.modules.consultations import slot_audit
from app.core import scope, users
from app.core.errors import ApiError
from app.core.constants import CONSULTATION_WINDOW_DAYS
from app.core.schedule import KST
from app.modules.consultations import bookings, slots as timetable
from app.modules.orchestration.interfaces import CardDraft


def _locked(conn, org_id, card_id):
    from app.modules.cards.ports import get_card
    from app.modules.requests.ports import get_request

    initial = get_card(conn, org_id, card_id)
    if initial["kind"] != "consult_slots":
        raise ApiError(409, "INVALID_TRANSITION")
    req = get_request(conn, org_id, initial["request_id"], lock=True)
    card = get_card(conn, org_id, card_id, lock=True)
    if (card["request_id"] != req["id"] or req["type"] != "consultation" or card["kind"] != "consult_slots"
            or card["status"] not in ("pending", "in_review", "unassigned")):
        raise ApiError(409, "INVALID_TRANSITION")
    return req, card


def _insert(conn, org_id, card_id, teacher, candidates, round_no=None):
    if not candidates:
        return []
    if round_no is None:
        round_no = conn.scalar(text("""
            SELECT coalesce(max(round),0)+1 FROM consultation_slots WHERE org_id=:org AND card_id=:card
        """), {"org": org_id, "card": card_id})
    saved = []
    for rank, candidate in enumerate(candidates, 1):
        saved.append(dict(conn.execute(text("""
            INSERT INTO consultation_slots (card_id,org_id,teacher_id,room_id,period,round,rank)
            VALUES (:card,:org,:teacher,:room,tstzrange(:start,:end,'[)'),:round,:rank)
            RETURNING id,status
        """), {"card": card_id, "org": org_id, "teacher": teacher, "room": candidate["room_id"],
               "start": candidate["start"], "end": candidate["end"], "round": round_no, "rank": rank}).mappings().one()))
    slot_audit.proposed(conn, org_id, card_id, candidates)
    return saved


def _active(conn, org_id, card_id):
    return conn.execute(text("""
        SELECT *,lower(period) AS start,upper(period) AS end FROM consultation_slots
        WHERE org_id=:org AND card_id=:card AND status IN ('proposed','chosen_by_parent')
        ORDER BY round,rank FOR NO KEY UPDATE
    """), {"org": org_id, "card": card_id}).mappings().all()


def save_slots(conn: Connection, org_id: UUID, card_id: UUID, slots: list[dict]) -> list[int]:
    """같은 제안의 재전달은 기존 ID를 반환한다. 다른 제안으로 교체할 때는 repropose_slots를 쓴다."""
    req, card = _locked(conn, org_id, card_id)
    teacher = card["assignee_id"]
    if req["status"] not in ("received", "classified", "assigned", "needs_info", "awaiting_review"):
        raise ApiError(409, "INVALID_TRANSITION")
    if not slots:
        return []
    if not teacher or len(slots) > 3:
        raise ApiError(422, "VALIDATION_FAILED")
    today = datetime.now(KST).date()
    for row in slots:
        if (not isinstance(row, dict) or row.get("teacher_id") != teacher or not isinstance(row.get("room_id"), UUID)
                or any(not isinstance(row.get(k), datetime) or not row[k].tzinfo for k in ("start", "end"))
                or not today <= row["start"].astimezone(KST).date() <= today + timedelta(days=CONSULTATION_WINDOW_DAYS)):
            raise ApiError(409, "INVALID_TRANSITION")
    if len({s["start"] for s in slots}) != len(slots):
        raise ApiError(422, "VALIDATION_FAILED")
    current = _active(conn, org_id, card_id)
    if current:
        keys = ("teacher_id", "room_id", "start", "end")
        if len(current) == len(slots) and all(a[k] == b[k] for a, b in zip(current, slots) for k in keys):
            return [s["id"] for s in current]
        raise ApiError(409, "INVALID_TRANSITION")
    bookings.lock_resources(conn, slots)
    rules = timetable.slot_rules(conn, org_id, teacher)
    if not all(timetable.still_available(conn, card, row, rules, mode=req["consult_mode"]) for row in slots):
        raise ApiError(409, "SLOT_TAKEN")
    return [s["id"] for s in _insert(conn, org_id, card_id, teacher, slots)]


def save_proposal(conn: Connection, org_id: UUID, dispatch_id: UUID, draft: CardDraft) -> UUID:
    """상담용 CardPorts.save_card. 서버 후보는 카드 JSON에 복사하지 않고 실제 슬롯으로 저장한다."""
    from app.modules.cards.commands import save_card
    from app.modules.orchestration.store import get_dispatch
    from app.modules.requests.ports import get_request

    initial = get_dispatch(conn, org_id, dispatch_id)
    request_id = initial["followup_request_id"] or UUID(str(initial["source_id"]))
    req = get_request(conn, org_id, request_id, lock=True)
    job = get_dispatch(conn, org_id, dispatch_id, lock=True)
    risk_held = job["status"] == "held" and conn.scalars(text("""
        SELECT code FROM agent_holds WHERE org_id=:org AND dispatch_id=:id AND released_at IS NULL
    """), dict(org=org_id, id=dispatch_id)).all() == ["H6"]
    if (job["work_type"] != "consultation" or (job["status"] not in ("open", "done") and not risk_held)
            or str(job["followup_request_id"] or job["source_id"]) != str(request_id)
            or req["type"] != "consultation" or draft.kind not in ("consult_slots", "needs_info")
            or (job["classroom_id"], job["child_id"]) != (req["classroom_id"], req["child_id"])):
        raise ApiError(409, "INVALID_TRANSITION")
    if draft.kind == "needs_info":  # 09가 교사가 확인할 reply_draft와 연결한다.
        return save_card(conn, org_id, dispatch_id, draft)
    candidates = draft.payload.get("slots")
    if not isinstance(candidates, list) or not candidates:
        raise ApiError(422, "VALIDATION_FAILED")
    with conn.begin_nested():
        card_id = save_card(conn, org_id, dispatch_id, replace(draft, payload={
            k: v for k, v in draft.payload.items() if k == "risk_reason"}))
        save_slots(conn, org_id, card_id, candidates)
        return card_id


def discard_slots(conn, org_id, card_id, *, chosen_only=False, slot_id=None):
    """호출자가 잠근 카드의 후보만 폐기한다. 확정 행과 과거 선택 시각은 건드리지 않는다."""
    conn.execute(text("""
        UPDATE consultation_slots SET status='discarded' WHERE org_id=:org AND card_id=:card
          AND (status='chosen_by_parent' OR (NOT :chosen AND status='proposed'))
          AND id=coalesce(CAST(:slot AS bigint),id)
    """), {"org": org_id, "card": card_id, "chosen": chosen_only, "slot": slot_id})


def repropose_slots(conn, org_id, card_id, slots):
    req, _ = _locked(conn, org_id, card_id)
    if req["status"] not in ("needs_info", "awaiting_review"):
        raise ApiError(409, "INVALID_TRANSITION")
    with conn.begin_nested():
        discard_slots(conn, org_id, card_id)
        return save_slots(conn, org_id, card_id, slots)


def choose_slots(conn: Connection, org_id: UUID, card_id: UUID, slot_ids: list[int], actor_id: UUID) -> None:
    req, card = _locked(conn, org_id, card_id)
    actor = users._user(conn.execute(text("SELECT * FROM users WHERE org_id=:org AND id=:actor AND is_active"),
                                     {"org": org_id, "actor": actor_id}).mappings().one_or_none())
    if (not actor or actor.role != "parent" or req["requester_id"] != actor_id
            or not scope._guardian(conn, actor, req["child_id"])):
        raise ApiError(403, "FORBIDDEN_ROLE")
    if req["status"] != "needs_info":
        raise ApiError(409, "INVALID_TRANSITION")
    if not 1 <= len(slot_ids) <= 3 or any(type(i) is not int for i in slot_ids):
        raise ApiError(422, "VALIDATION_FAILED")
    chosen = [s for s in _active(conn, org_id, card_id) if s["id"] in slot_ids]
    if len(chosen) != len(slot_ids):
        raise ApiError(404, "NOT_FOUND")
    bookings.lock_resources(conn, chosen)
    teacher = card["assignee_id"]
    rules = timetable.slot_rules(conn, org_id, teacher)
    for row in chosen:
        if row["start"] <= datetime.now(KST):
            raise ApiError(409, "SLOT_PAST")
        if row["teacher_id"] != teacher or not timetable.still_available(
                conn, card, row, rules, mode=req["consult_mode"]):
            raise ApiError(409, "SLOT_TAKEN")
    mark_chosen(conn, org_id, card_id, slot_ids)


def mark_chosen(conn, org_id, card_id, slot_ids):
    """A의 한 번의 선택은 같은 시각에 만료된다."""
    conn.execute(text("""
        UPDATE consultation_slots SET status=CASE WHEN id=ANY(:ids) THEN 'chosen_by_parent' ELSE 'proposed' END,
            chosen_at=CASE WHEN id=ANY(:ids) THEN statement_timestamp() END
        WHERE org_id=:org AND card_id=:card AND status IN ('proposed','chosen_by_parent')
    """), {"org": org_id, "card": card_id, "ids": slot_ids})


def mark_legacy_chosen(conn, card_id, selected):
    conn.execute(text("""
        UPDATE consultation_slots SET status='proposed',chosen_at=NULL
        WHERE card_id=:id AND status='chosen_by_parent'
    """), {"id": card_id})
    return [dict(conn.execute(text("""
        UPDATE consultation_slots SET status='chosen_by_parent',chosen_at=clock_timestamp()
        WHERE id=:id RETURNING id,status
    """), {"id": row["id"]}).mappings().one()) for row in selected]


def has_choice(conn, org_id, card_id):
    return conn.scalar(text("""
        SELECT EXISTS (SELECT FROM consultation_slots
                       WHERE org_id=:org AND card_id=:card AND status='chosen_by_parent')
    """), dict(org=org_id, card=card_id))


def reset_expired(conn, org_id, card_id):
    """접수 주인이 awaiting_review를 잠근 뒤 호출하고 반환 건수로 상태 전이를 결정한다."""
    return conn.execute(text("""
        UPDATE consultation_slots SET status='proposed',chosen_at=NULL WHERE org_id=:org AND card_id=:card
          AND status='chosen_by_parent' AND chosen_at<=now()-interval '24 hours'
    """), {"org": org_id, "card": card_id}).rowcount


def expire_slots(conn: Connection, org_id: UUID, card_id: UUID) -> None:
    req, _ = _locked(conn, org_id, card_id)
    if req["status"] == "awaiting_review":
        reset_expired(conn, org_id, card_id)


def reassign_legacy_slots(connection, card):
    """기존 선택은 새 담당자의 바쁜 시간이나 확정 예약과 겹칠 때만 취소한다."""
    slots = connection.execute(text("""
        SELECT s.id,s.status,
            (EXISTS (SELECT 1 FROM staff_busy_blocks b
                WHERE b.org_id=s.org_id AND b.user_id=:teacher AND b.period && s.period)
             OR EXISTS (SELECT 1 FROM consultation_bookings b
                WHERE b.org_id=s.org_id AND b.status='confirmed'
                  AND (b.teacher_id=:teacher OR (b.room_id=s.room_id AND b.mode='in_person'
                       AND q.consult_mode IS DISTINCT FROM 'video'))
                  AND tstzrange(lower(b.period),coalesce(b.expected_end_at,upper(b.period)),'[)') && s.period)
            ) AS conflicts
        FROM consultation_slots s JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
        JOIN requests q ON (q.id,q.org_id)=(c.request_id,c.org_id)
        WHERE s.card_id=:id AND s.status IN ('proposed','chosen_by_parent')
    """), {"id": card["id"], "teacher": card["assignee_id"]}).mappings().all()
    discarded = [s["id"] for s in slots if s["conflicts"]]
    reset = any(s["conflicts"] and s["status"] == "chosen_by_parent" for s in slots)
    connection.execute(text("UPDATE consultation_slots SET status='discarded' WHERE id=ANY(:ids)"),
                       {"ids": discarded})
    _transfer(connection, card, reset)
    return (len(discarded), reset) if slots else (3, True)


def reassign_slots(conn, org_id, card_id):
    """카드 주인이 담당자를 바꾼 뒤 재검사한다. 보충할 수와 보호자 재선택 여부를 돌려준다."""
    req, card = _locked(conn, org_id, card_id)
    teacher = card["assignee_id"]
    if not teacher or req["status"] in ("sent_or_booked", "completed", "rejected"):
        raise ApiError(409, "INVALID_TRANSITION")
    current = _active(conn, org_id, card_id)
    bookings.lock_resources(conn, [dict(s, teacher_id=teacher) for s in current])
    rules = timetable.slot_rules(conn, org_id, teacher)
    bad = [s for s in current if not timetable.still_available(conn, card, s, rules, mode=req["consult_mode"])]
    reset = any(s["status"] == "chosen_by_parent" for s in bad)
    for row in bad:
        discard_slots(conn, org_id, card_id, slot_id=row["id"])
    _transfer(conn, card, reset)
    return (len(bad), reset) if current else (3, True)


def _transfer(conn, card, reset):
    conn.execute(text("""
        UPDATE consultation_slots SET teacher_id=:teacher,
            status=CASE WHEN :reset THEN 'proposed' ELSE status END,
            chosen_at=CASE WHEN :reset THEN NULL ELSE chosen_at END
        WHERE org_id=:org AND card_id=:card AND status IN ('proposed','chosen_by_parent')
    """), {"org": card["org_id"], "card": card["id"], "teacher": card["assignee_id"], "reset": reset})


def finish_booking(conn, org_id, card_id, slot_id):
    """확정 예약과 연결된 후보만 확정하고 같은 카드의 나머지 후보를 닫는다."""
    conn.execute(text("""
        UPDATE consultation_slots SET status=CASE WHEN id=:slot THEN 'confirmed' ELSE 'discarded' END
        WHERE org_id=:org AND card_id=:card AND EXISTS (
            SELECT 1 FROM consultation_bookings b JOIN consultation_slots s ON s.id=b.slot_id
            WHERE b.org_id=:org AND s.card_id=:card AND b.slot_id=:slot AND b.status='confirmed')
    """), {"org": org_id, "card": card_id, "slot": slot_id})


def book_slot(conn: Connection, org_id: UUID, request_id: UUID, slot_id: int, confirmed_by: UUID,
              mode: str = "in_person") -> UUID:
    """H8. 카드 주인이 사람 버튼의 권한·편집판·보류를 확인한 뒤에만 호출한다."""
    card_id = conn.scalar(text("SELECT card_id FROM consultation_slots WHERE org_id=:org AND id=:id"),
                          {"org": org_id, "id": slot_id})
    if not card_id:
        raise ApiError(404, "NOT_FOUND")
    req, card = _locked(conn, org_id, card_id)
    if req["id"] != request_id or req["status"] != "awaiting_review" or card["status"] != "pending":
        raise ApiError(409, "INVALID_TRANSITION")
    slot = next((s for s in _active(conn, org_id, card_id) if s["id"] == slot_id), None)
    if not slot or slot["status"] != "chosen_by_parent":
        raise ApiError(409, "SLOT_NOT_CHOSEN")
    if confirmed_by != card["assignee_id"] or confirmed_by != slot["teacher_id"]:
        raise ApiError(403, "FORBIDDEN_ROLE")
    with conn.begin_nested():
        booking = bookings.book_slot(conn, slot, request_id=request_id, confirmed_by=confirmed_by, card=card,
                                     mode=mode)
        finish_booking(conn, org_id, card_id, slot_id)
        return booking
