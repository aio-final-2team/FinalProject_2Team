"""API의 카드 담당 교사 확인 뒤 호출해요. 최종 충돌 판정은 DB 배제 제약이 맡아요."""

from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.consultations import slot_audit
from app.core import consultation_video
from app.core.consultation_alerts import expected_start
from app.core.errors import ApiError
from app.core.schedule import KST


def lock_resources(connection, slots):
    # 여러 후보도 담임 전체 → 상담실 전체, 각 ID 순서로 잡아요.
    for kind, field in (("staff", "teacher_id"), ("room", "room_id")):
        for resource_id in sorted({str(slot[field]) for slot in slots}):
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                               {"key": f"consult:{kind}:{resource_id}"})


def _taken(connection, booking, start, end, *, mode, teacher=None):
    """다른 확정 예약과 겹치는지 늦어진 시간까지 봐요. 상담실은 대면끼리만 겹치고, 담임은 teacher를 줄 때만 봐요."""
    return connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM consultation_bookings b
          WHERE b.org_id=:org AND b.status='confirmed' AND b.request_id<>:request
            AND (b.teacher_id=CAST(:teacher AS uuid) OR (b.room_id=:room AND :in_person AND b.mode='in_person'))
            AND tstzrange(lower(b.period),coalesce(b.expected_end_at,upper(b.period)),'[)') && tstzrange(:start,:end,'[)'))
    """), {"org": booking["org_id"], "request": booking["request_id"], "teacher": teacher,
           "room": booking["room_id"], "in_person": mode == "in_person", "start": start, "end": end})


def book_slot(connection, slot, *, request_id, confirmed_by, card=None, mode="in_person"):
    try:
        lock_resources(connection, [slot])
        if connection.scalar(text("SELECT :start<=clock_timestamp()"), {"start": slot["period"].lower}):
            raise ApiError(409, "SLOT_PAST")
        if card is not None:
            from app.modules.consultations.slots import slot_rules, still_available

            if connection.scalar(text("SELECT :chosen<=clock_timestamp()-interval '24 hours'"), {"chosen": slot["chosen_at"]}):
                raise ApiError(409, "SLOT_NOT_CHOSEN")
            rules = slot_rules(connection, slot["org_id"], confirmed_by)
            if not still_available(connection, card, slot, rules, mode=mode, booking=True):
                raise ApiError(409, "SLOT_TAKEN")
        elif connection.scalar(text("""
            SELECT EXISTS (SELECT 1 FROM staff_busy_blocks
              WHERE org_id=:org AND user_id=:teacher AND period && :period)
        """), {"org": slot["org_id"], "teacher": slot["teacher_id"], "period": slot["period"]}
        ) or _taken(connection, {**slot, "request_id": request_id}, slot["period"].lower, slot["period"].upper,
                    mode=mode, teacher=slot["teacher_id"]):
            raise ApiError(409, "SLOT_TAKEN")
        return connection.scalar(text("""
            INSERT INTO consultation_bookings (org_id,request_id,slot_id,teacher_id,room_id,period,confirmed_by,
                                               mode,video_room)
            VALUES (:org,:request,:slot,:teacher,:room,:period,:user,:mode,:video_room) RETURNING id
        """), {"org": slot["org_id"], "request": request_id, "slot": slot["id"],
               "teacher": slot["teacher_id"], "room": slot["room_id"], "period": slot["period"], "user": confirmed_by,
               "mode": mode, "video_room": consultation_video.new_room() if mode == "video" else None})
    except DBAPIError as error:
        slot_audit.conflict("booking", error.orig.sqlstate)
        if error.orig.sqlstate in ("40P01", "23P01") or (
            error.orig.sqlstate == "23505"
            and error.orig.diag.constraint_name == "consultation_bookings_one_per_request"
        ):
            # 호출 쪽 savepoint를 되돌린 뒤 승인 없이 재제안·상태·알림을 저장해요.
            raise ApiError(409, "SLOT_TAKEN") from error
        raise


def hand_over(connection, org_id, request_id, teacher):
    """아직 시작하지 않은 확정 상담을 새 담임에게 넘겨요. 그 시간에 새 담임의 다른 확정 상담이 있으면 그대로 둬요. 넘긴 예약 ID를 돌려줘요."""
    row = connection.execute(text("""
        SELECT * FROM consultation_bookings WHERE org_id=:org AND request_id=:request AND status='confirmed'
          AND teacher_id<>:teacher AND lower(period)>clock_timestamp()
    """), {"org": org_id, "request": request_id, "teacher": teacher}).mappings().one_or_none()
    if row is None:
        return None
    lock_resources(connection, [row, {**row, "teacher_id": teacher}])
    if _taken(connection, row, row["period"].lower, row["period"].upper, mode="video", teacher=teacher):
        return None
    values = {"id": row["id"], "slot": row["slot_id"], "teacher": teacher}
    connection.execute(text("UPDATE consultation_bookings SET teacher_id=:teacher WHERE id=:id"), values)
    connection.execute(text("UPDATE consultation_slots SET teacher_id=:teacher WHERE id=:slot"), values)
    return row["id"]


def upcoming(connection, org_id, classroom_id, teacher):
    """그 반 아이의 아직 시작하지 않은 확정 상담 가운데 이 선생님이 맡은 것이에요."""
    return connection.execute(text("""
        SELECT b.id,b.request_id FROM consultation_bookings b JOIN requests r ON (r.org_id,r.id)=(b.org_id,b.request_id)
        WHERE b.org_id=:org AND r.classroom_id=:room AND b.teacher_id=:teacher AND b.status='confirmed'
          AND lower(b.period)>clock_timestamp() ORDER BY b.id
    """), {"org": org_id, "room": classroom_id, "teacher": teacher}).all()


def require_room(connection, booking, start, end):
    """화상을 대면으로 바꾸기 전에 봐요. 다른 대면 예약이나 다른 보호자가 24시간 확보한 대면 후보가 있으면 409예요."""
    if _taken(connection, booking, start, end, mode="in_person") or connection.scalar(text("""
        SELECT EXISTS (SELECT 1 FROM consultation_slots s JOIN cards c ON (c.id,c.org_id)=(s.card_id,s.org_id)
          JOIN requests q ON (q.id,q.org_id)=(c.request_id,c.org_id)
          WHERE s.org_id=:org AND s.room_id=:room AND q.id<>:request AND s.status='chosen_by_parent'
            AND s.chosen_at>clock_timestamp()-interval '24 hours' AND q.consult_mode IS DISTINCT FROM 'video'
            AND s.period && tstzrange(:start,:end,'[)'))
    """), {"org": booking["org_id"], "room": booking["room_id"], "request": booking["request_id"],
           "start": start, "end": end}):
        raise ApiError(409, "SLOT_TAKEN")


def set_mode(connection, booking, mode):
    """시작 전 예약의 방식을 바꿔요."""
    if mode == "in_person":
        require_room(connection, booking, booking["period"]["start"], booking["period"]["end"])
    try:
        with connection.begin_nested():
            connection.execute(text("UPDATE consultation_bookings SET mode=:mode,video_room=:room WHERE id=:id"),
                               {"id": booking["id"], "mode": mode,
                                "room": consultation_video.new_room() if mode == "video" else None})
    except DBAPIError as error:
        slot_audit.conflict("mode", error.orig.sqlstate)
        if error.orig.sqlstate in ("40P01", "23P01"):  # 확인한 뒤 같은 상담실이 동시에 확정됐어요.
            raise ApiError(409, "SLOT_TAKEN") from error
        raise


def expected_start_at(connection, booking, now=None):
    """예약 행(consultation_bookings) 하나의 예상 시작. 앞 상담이 늦어지지 않았으면 None이에요.
    호출자의 트랜잭션에서 읽기만 하고 잠그지 않아요."""
    start = booking["period"].lower
    delayed = connection.execute(text("""
        SELECT b.*,lower(b.period) AS start,upper(b.period) AS scheduled_end
        FROM consultation_bookings b JOIN requests r ON (r.id,r.org_id)=(b.request_id,b.org_id)
        WHERE b.org_id=:org AND b.status='confirmed' AND r.status='sent_or_booked' AND b.expected_end_at>:start
          AND upper(b.period)<=:start AND (b.teacher_id=:teacher OR b.room_id=:room)
    """), {"org": booking["org_id"], "start": start, "teacher": booking["teacher_id"],
           "room": booking["room_id"]}).mappings().all()
    return expected_start({**booking, "start": start}, delayed, now or datetime.now(KST))


def confirmed(connection, org_id, request_id):
    """요청 상세와 확정 응답이 같이 쓰는 확정 예약 모양이에요. 없으면 None이에요."""
    now = datetime.now(KST)
    row = connection.execute(text("""
        SELECT b.*,r.name AS room,n.created_at AS noted_at
        FROM consultation_bookings b JOIN rooms r ON (r.id,r.org_id)=(b.room_id,b.org_id)
        LEFT JOIN consultation_notes n ON (n.booking_id,n.org_id)=(b.id,b.org_id)
        WHERE b.request_id=:request AND b.org_id=:org AND b.status IN ('confirmed','done')
    """), {"org": org_id, "request": request_id}).mappings().one_or_none()
    if row is None:
        return None
    booking = dict(row, period={"start": row["period"].lower, "end": row["period"].upper})
    return consultation_video.view(booking, row["room"], expected_start_at(connection, row, now), row["noted_at"], now)
