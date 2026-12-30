"""영상 입장권, 상담 제안, 제약 충돌을 원문 없이 센다."""

import logging
from contextlib import contextmanager

from sqlalchemy import text

from app.core.consultation_video import closes_at
from app.core.errors import ApiError
from app.core.log_policy import RECORD_ONLY
from app.modules.cards.ports import get_card
from app.modules.requests.events import record

log = logging.getLogger(__name__)


def conflict(operation, state):
    if state in ("23P01", "23505"):
        log.warning("operation=%s constraint_code=%s conflict_count=1", operation, state)


@contextmanager
def joining():
    attempt = dict(booking_match=False, expired=None, offset_band="unknown")
    try:
        yield attempt
    except ApiError:
        log.warning("operation=join booking_match=%s expired=%s offset_band=%s denied=True denied_count=1",
                    *attempt.values())
        raise


def matched(attempt, booking, now):
    start, end = booking["period"]["start"], booking["period"]["end"]
    band = "early" if now < start else "scheduled" if now <= end else "late"
    attempt.update(booking_match=True, expired=now > closes_at(booking), offset_band=band)


class Candidates(list):
    """도구에 보여 주는 각 시간 후보와 분리해 선택 출처만 저장 명령으로 전한다."""

    def __init__(self, rows, explicit, preference):
        super().__init__(rows)
        self.source = "current" if explicit else "memory" if preference else "default"
        self.wish = dict(explicit or {})

    def __getitem__(self, key):
        rows = super().__getitem__(key)
        return Candidates(rows, self.wish, self.source == "memory") if isinstance(key, slice) else rows


def last_wish(conn, org, request_id, today):
    """이 요청의 후보를 찾을 때 읽어 둔 희망 구조값. 기록이 없으면 None이고, 지난 날짜는 빼고 요일·시각만 돌려준다."""
    wish = saved_wish(conn, org, request_id)
    if wish is None:
        return None

    def ahead(one):
        past = max(one.get("date_from", ""), one.get("date_to", ""), "") <= today.isoformat()
        return {k: v for k, v in one.items() if not past or k not in ("date_from", "date_to")}

    return ahead(wish) | ({"others": [ahead(one) for one in wish["others"]]} if "others" in wish else {})


def saved_wish(conn, org, request_id):
    return conn.scalar(text("""
        SELECT detail->'wish' FROM events WHERE org_id=:org AND request_id=:id AND detail ? 'wish'
        ORDER BY id DESC LIMIT 1
    """), dict(org=org, id=request_id))


def offered_outside(conn, org, request_id):
    """상담 시간 밖의 때를 바라 가까운 후보를 이미 한 번 드린 요청인지."""
    return conn.scalar(text("""
        SELECT EXISTS (SELECT FROM events WHERE org_id=:org AND request_id=:id AND detail->'wish'->>'outside_hours'='true')
    """), dict(org=org, id=request_id))


def off_wish(conn, org, request_id, offered, now, *, mixed=False):
    """희망 밖 후보 안내 여부예요. A 경로는 후보 일부가 벗어나도 표시해요."""
    from app.modules.consultations.slots import preference_key

    wish = saved_wish(conn, org, request_id)
    if not wish or not offered:
        return False
    key = preference_key(wish, now)
    return any(key(slot)[0] for slot in offered) if mixed else all(key(slot)[0] for slot in offered)


def proposed(conn, org, card, candidates):
    rid, reason, periods = conn.execute(text("""
        SELECT c.request_id, last.code, ARRAY(
            SELECT s.period FROM consultation_slots s WHERE s.org_id=:org AND s.card_id=last.card_id
              AND s.round=(SELECT max(round) FROM consultation_slots WHERE card_id=last.card_id)
              AND (s.chosen_at IS NOT NULL OR NOT EXISTS (
                    SELECT FROM consultation_slots p WHERE p.card_id=s.card_id AND p.round=s.round AND p.chosen_at IS NOT NULL)))
        FROM (VALUES (CAST(:rid AS uuid))) c(request_id) LEFT JOIN LATERAL (
            SELECT card_id,detail->>'reason_code' AS code FROM events
            WHERE org_id=:org AND request_id=c.request_id AND action='rejected' ORDER BY id DESC LIMIT 1) last ON true
    """), dict(org=org, rid=get_card(conn, org, card)["request_id"])).one()
    comparable = reason == "slot_unavailable" and bool(periods)
    wish = {"wish": candidates.wish} if isinstance(candidates, Candidates) else {}
    repeated = sum(any(row["start"] < p.upper and p.lower < row["end"] for p in periods) for row in candidates)
    record(conn, dict(id=rid, org_id=org), "checked", card=dict(id=card), feature="consultation_slots",
           preference_source=getattr(candidates, "source", "unknown"),
           compared_count=len(candidates) if comparable else 0, repeated_condition_count=repeated if comparable else None, **wish, **RECORD_ONLY)
