"""영상 입장권, 상담 제안, 제약 충돌을 원문 없이 센다."""

import logging
from contextlib import contextmanager
from datetime import timedelta

from app.core.pii_fields import event_query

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
    attempt.update(booking_match=True, expired=now > end + timedelta(minutes=30), offset_band=band)


class Candidates(list):
    """도구에 보여 주는 각 시간 후보와 분리해 선택 출처만 저장 명령으로 전한다."""

    def __init__(self, rows, explicit, preference):
        super().__init__(rows)
        self.source = "current" if explicit else "memory" if preference else "default"

    def __getitem__(self, key):
        rows = super().__getitem__(key)
        return Candidates(rows, self.source == "current", self.source == "memory") if isinstance(key, slice) else rows


def proposed(conn, org, card, candidates):
    rid, detail, periods = conn.execute(event_query("""
        SELECT c.request_id, jsonb_build_object('detail',coalesce(last.detail,'{}'::jsonb),'secure_detail',last.secure_detail) AS detail, ARRAY(
            SELECT s.period FROM consultation_slots s WHERE s.org_id=:org AND s.card_id=last.card_id
              AND s.round=(SELECT max(round) FROM consultation_slots WHERE card_id=last.card_id)
              AND (s.chosen_at IS NOT NULL OR NOT EXISTS (
                    SELECT FROM consultation_slots p WHERE p.card_id=s.card_id AND p.round=s.round AND p.chosen_at IS NOT NULL)))
        FROM (VALUES (CAST(:rid AS uuid))) c(request_id) LEFT JOIN LATERAL (
            SELECT card_id,detail,secure_detail FROM events
            WHERE org_id=:org AND request_id=c.request_id AND action='rejected' ORDER BY id DESC LIMIT 1) last ON true
    """), dict(org=org, rid=get_card(conn, org, card)["request_id"])).one()
    reason = detail.get("reason_code")
    comparable = reason == "slot_unavailable" and bool(periods)
    repeated = sum(any(row["start"] < p.upper and p.lower < row["end"] for p in periods) for row in candidates)
    record(conn, dict(id=rid, org_id=org), "checked", card=dict(id=card), feature="consultation_slots",
           preference_source=getattr(candidates, "source", "unknown"),
           compared_count=len(candidates) if comparable else 0, repeated_condition_count=repeated if comparable else None, **RECORD_ONLY)
