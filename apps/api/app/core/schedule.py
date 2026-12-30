"""주말·공휴일을 제외한 기한과 근무 시간 밖 알림(API 설계 6.5·6.6)."""

from datetime import datetime, time, timedelta

from app.core.config import settings
from app.core.clock import KST, now_kst as now_kst, today_kst as today_kst
from app.core.request_rules import RISK_TYPES

# 이미 끝난 일을 또 하지 않게 하는 알림이라 요청 종류와 근무 시간에 상관없이 바로 가요. 만들 때와 보낼 때가 같은 목록을 봐요.
IMMEDIATE_KINDS = frozenset({"care_handled"})


def working_day(day):
    return day.weekday() < 5 and day not in settings.holidays


def closed_on(day, closed=()):
    """선생님이 원 일정에서 확인한 쉬는 날(휴원·방학) 안인지 봐요.
    closed는 backend.calendar.closed_spans가 주는 (시작, 끝 또는 None) 목록이에요."""
    return any(start <= day <= (end or start) for start, end in closed)


def school_day(day, closed=()):
    """원이 여는 날인지 하나로 정해요: 주말·HOLIDAYS·선생님이 확인한 원 일정의 쉬는 날(휴원·방학)이 아니면 열어요."""
    return working_day(day) and not closed_on(day, closed)


def next_school_day(day, closed=()):
    following = day + timedelta(days=1)
    while not school_day(following, closed):
        following += timedelta(days=1)
    return following


def due_at(start: datetime, request_type=None, risk_level=None, kind=None):
    start = start.astimezone(KST)
    if kind in ("needs_info", "rule_proposal"):
        return None
    if kind == "daily_note":
        return datetime.combine(start.date(), time(17), KST)
    if request_type in RISK_TYPES and risk_level in ("urgent", "uncertain"):
        return start + timedelta(hours=2)
    remaining = timedelta(hours=4 if request_type == "inquiry" else 24)
    while remaining:
        midnight = datetime.combine(start.date() + timedelta(days=1), time(), KST)
        if not working_day(start.date()):
            start = midnight
            continue
        available = midnight - start
        if remaining <= available:
            return start + remaining
        remaining -= available
        start = midnight


def deliver_after(start: datetime, role: str, risk_level=None, risk_category=None, *, request_type=None,
                  user_id=None, connection=None, lookup=None):
    start = start.astimezone(KST)
    if (request_type == "pickup" or role == "parent"
            or (risk_level == "urgent" and risk_category in settings.immediate_risk_categories)):
        return start
    if request_type == "medication":
        # 투약은 근무일 08:30~19:00이면 방해금지 시간이어도 바로, 그 밖이면 다음 근무일 08:30이에요(API 설계 6.6).
        opening, closing = settings.medication_hours
        while not working_day(start.date()) or start.time() > closing:
            start = datetime.combine(start.date() + timedelta(days=1), opening, KST)
        return max(start, datetime.combine(start.date(), opening, KST))
    if user_id is not None and role in ("teacher", "director"):
        from app import backend
        quiet = (lookup or backend.notification_settings.get)(user_id, connection=connection)
        if quiet["quiet_start"] is not None:
            begin, end = (time.fromisoformat(quiet[key]) for key in ("quiet_start", "quiet_end"))
            clock = start.time()
            if (begin < end and begin <= clock < end) or (begin > end and (clock >= begin or clock < end)):
                day = start.date() + timedelta(days=int(begin > end and clock >= begin))
                start = datetime.combine(day, end, KST)
            while not working_day(start.date()):
                start = datetime.combine(start.date() + timedelta(days=1), end, KST)
            return start
    opening, closing = settings.work_hours
    while not working_day(start.date()) or start.time() >= closing:
        start = datetime.combine(start.date() + timedelta(days=1), opening, KST)
    return max(start, datetime.combine(start.date(), opening, KST))
