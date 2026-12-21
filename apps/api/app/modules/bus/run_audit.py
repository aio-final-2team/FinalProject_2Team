"""운행 종료 시 마지막 도착 전 예측과 실제 생성된 보호자 알림을 대조한다."""

import logging
import os
from collections import Counter
from datetime import datetime

from sqlalchemy import text

from app.core import bus as rules
from app.core.log_policy import best_effort


@best_effort
def arrivals(conn, run, load_stops):
    errors, seen = Counter(), {}
    with conn.begin_nested():
        stops = load_stops(conn, run["route_id"])
        for stop in rules.ordered(stops, run["direction"]):
            key = str(stop["id"])
            if key not in run["stop_arrivals"]:
                break
            at = datetime.fromisoformat(run["stop_arrivals"][key])
            points = list(conn.execute(text("""
                SELECT latitude,longitude,recorded_at FROM bus_positions
                WHERE run_id=:id AND recorded_at<:at ORDER BY id DESC LIMIT 5
            """), dict(id=run["id"], at=at)).mappings())[::-1]
            prior = dict(run, status="running", stop_arrivals=seen)
            eta = rules.view(prior, stops, points, stop["id"])["estimated_arrival_at"]
            if eta:
                delta = abs((at - eta).total_seconds())
                errors["within_1m" if delta <= 60 else "within_5m" if delta <= 300 else "over_5m"] += 1
            else:
                errors["unknown"] += 1
            seen[key] = at
    run["_errors"] = dict(errors)


@best_effort
def finished(conn, run):
    if run["status"] != "ended" or "_errors" not in run:
        return
    with conn.begin_nested():
        statement = text("""
            SELECT count(*) FROM bus_stop_children a JOIN bus_stops s ON s.id=a.stop_id
            JOIN child_guardians g ON g.child_id=a.child_id AND g.org_id=:org_id
            JOIN users u ON u.id=g.user_id AND u.org_id=g.org_id AND u.role='parent' AND u.is_active
            WHERE s.route_id=:route_id AND a.direction=:direction AND NOT EXISTS (
                SELECT FROM notifications n WHERE n.org_id=:org_id
                  AND n.dedupe_key=concat('bus:',CAST(:id AS text),':',a.child_id,':',u.id))
        """)
        if os.getenv("DB_APP_URL"):
            statement = text("SELECT pii_admin.missing_bus_alerts(:org_id,:route_id,:direction,:id)")
        missing = conn.scalar(statement, run)
    logging.getLogger(__name__).info("run_id=%s eta_error_band=%s missing_alert_count=%d", run["id"], run["_errors"], missing)
