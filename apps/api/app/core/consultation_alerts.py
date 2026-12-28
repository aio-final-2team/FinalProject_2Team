"""예약 시간과 담임이 기록한 지연만 읽어요. 시간이 지났다고 지연을 추측하지 않아요."""

from datetime import timezone, timedelta

from app.core.constants import NOTIFICATION_TITLES, korean_when
from app.core.schedule import KST

ENDING = "consultation_ending"
DELAYED = "consultation_delayed"
STARTING = "consultation_starting"
KINDS = (ENDING, DELAYED, STARTING)
# 지금 상담이 길어진다는 안내. 저장하는 알림 종류는 DELAYED 그대로이고 키·제목·문구만 달라요.
EXTENDED = "consultation_extended"


def stored_kind(kind):
    return DELAYED if kind == EXTENDED else kind


def title(kind):
    return "상담이 조금 길어져요" if kind == EXTENDED else NOTIFICATION_TITLES[kind]


def recipients(booking, kind):
    parent = [booking["requester_id"]]
    return parent if kind == EXTENDED else [booking["teacher_id"], *parent]


def valid_delay(start, scheduled_end, expected_end, now):
    return (expected_end.tzinfo is not None and start <= now
            and expected_end > max(scheduled_end, now)
            and expected_end <= scheduled_end + timedelta(hours=3)
            and expected_end.astimezone(KST).date() == start.astimezone(KST).date())


def notification_key(booking, kind, until, recipient):
    revision = (until or booking["end"]).astimezone(timezone.utc).isoformat()
    return f"consultation:{booking['id']}:{kind}:{revision}:{recipient}"


def expected_start(booking, bookings, now):
    """담임이 늦어짐을 기록한 앞 상담이 이 예약 시작을 넘기면 그 끝 시각이에요. 알림과 예약 응답이 같이 써요.
    담임은 방식과 관계없이 겹치고, 상담실은 두 예약이 모두 대면일 때만 겹쳐요."""
    return max((prior["expected_end_at"] for prior in bookings
                if prior["status"] == "confirmed" and prior["org_id"] == booking["org_id"]
                and prior["id"] != booking["id"] and prior["start"] <= now
                and prior["scheduled_end"] <= booking["start"] and prior["expected_end_at"]
                and prior["expected_end_at"] > max(now, booking["start"])
                and (prior["teacher_id"] == booking["teacher_id"]
                     or (prior["room_id"] == booking["room_id"]
                         and prior["mode"] == booking["mode"] == "in_person"))), default=None)


def alerts(bookings, now):
    for booking in bookings:
        if booking["status"] != "confirmed" or booking["end"] <= now:
            continue
        # 시작 10분 전(그보다 늦게 잡혔으면 바로) 한 번. 키에 시작 시각이 있어 시간이 바뀌면 새로 가요.
        if now < booking["start"] <= now + timedelta(minutes=10):
            yield booking, STARTING, booking["start"]
        if booking["start"] <= now and booking["end"] - timedelta(minutes=10) <= now:
            yield booking, ENDING, None
        if booking["start"] <= now and booking["expected_end_at"]:
            yield booking, EXTENDED, booking["expected_end_at"]
        until = expected_start(booking, bookings, now)
        if until:
            yield booking, DELAYED, until


def message(booking, kind, candidates, *, parent=False):
    if kind == STARTING:
        return f"{booking['start'].astimezone(KST):%H:%M}에 상담이 시작돼요."
    if kind == EXTENDED:
        return f"지금 상담이 예정보다 길어져 {korean_when(booking['end'])}쯤 끝날 예정이에요."
    if kind == ENDING and parent:
        return (f"상담이 {booking['end'].astimezone(KST):%H:%M}에 끝날 예정이에요. "
                "더 나누고 싶은 이야기가 있으면 지금 선생님께 말씀해 주세요.")
    if kind == ENDING:
        return f"상담 예정 종료 {korean_when(booking['end'])}까지 10분 이내예요. 마무리를 준비해 주세요."
    prefix = "앞 상담이 늦어져 예약 시간에 영향이 있어요. "
    if not candidates:
        return prefix + "가능한 대체 시간이 없어 선생님과 다른 날짜를 확인해 주세요."
    times = ", ".join(f"{korean_when(s['start'])}~{s['end'].astimezone(KST):%H:%M}" for s in candidates)
    return prefix + f"대체 시간 제안: {times}. 확정된 시간이 아니에요. 선생님과 확인해 주세요."
