"""돌봄의 할 날. 날짜 미확정과 날짜 칸이 없던 옛 요청을 구별해요."""

from app.core.schedule import KST


def care_day(req):
    detail = req.get("care_detail") or {}
    if req.get("date_unclear") or detail.get("split_date_unclear") and "date" in detail.get("care_checks", ()):
        return None
    return req.get("care_date") or (req["created_at"].astimezone(KST).date() if req.get("created_at") else None)


def care_day_sql(alias="r"):
    """alias는 코드에 적힌 SQL 별칭만 받아요. 날짜별 조회에 같은 기준을 써요."""
    return (f"CASE WHEN {alias}.care_detail->>'split_date_unclear'='true' "
            f"AND {alias}.care_detail->'care_checks' ? 'date' THEN NULL "
            f"ELSE COALESCE({alias}.care_date,({alias}.created_at AT TIME ZONE 'Asia/Seoul')::date) END")
