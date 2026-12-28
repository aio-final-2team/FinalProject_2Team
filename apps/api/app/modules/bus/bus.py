"""운행 행을 잠그고 위치·중복 알림·종료 삭제를 같은 트랜잭션에 저장해요."""

import json
from datetime import datetime, time, timedelta

from sqlalchemy import text

from app.modules.bus import run_audit
from app.core import bus as rules
from app.core.config import settings
from app.core.db import transaction
from app.core.schedule import closed_on
from app.core.errors import ApiError
from app.modules.documents.calendar import closed_spans
from app.modules.notifications.notifications import enqueue


def stops(connection, route_id):
    return [dict(s) for s in connection.execute(text("SELECT id,stop_order,name,latitude,longitude FROM bus_stops "
        "WHERE route_id=:id ORDER BY stop_order"), {"id": route_id}).mappings()]


def positions(connection, run_id):
    return [dict(p) for p in connection.execute(text("SELECT * FROM (SELECT * FROM bus_positions WHERE run_id=:id "
        "ORDER BY id DESC LIMIT 5) p ORDER BY id"), {"id": run_id}).mappings()]


def end(c, run, reason):
    if run["status"] != "running":
        return
    run_audit.arrivals(c, run, stops)
    run.update(status="ended", ended_at=rules.now())
    c.execute(text("UPDATE bus_runs SET status='ended',ended_at=:ended_at WHERE id=:id"), run)
    c.execute(text("DELETE FROM bus_positions WHERE run_id=:id"), run)
    # 종료 이력의 기존 두 칸은 유지하고 같은 운행의 삭제 검사를 붙인다.
    detail = json.dumps({"run_id": str(run["id"]), "reason": reason})
    c.execute(text("""INSERT INTO events(org_id,actor_type,action,detail)
        SELECT :org_id,'system','checked',CAST(:detail AS jsonb) || jsonb_build_object('remaining_position_count',count(*))
        FROM bus_positions WHERE run_id=:id
        UNION ALL SELECT :org_id,'system','completed',CAST(:detail AS jsonb)"""), run | {"detail": detail})


def auto_end(org_id=None):
    count = 0
    with transaction() as c:
        for row in c.execute(text("SELECT * FROM bus_runs WHERE status='running' "
            "AND (CAST(:org AS uuid) IS NULL OR org_id=:org) ORDER BY id FOR UPDATE"), {"org": org_id}).mappings():
            run = dict(row)
            if rules.idle(run, positions(c, run["id"])):
                end(c, run, "idle")
                run_audit.finished(c, run)
                count += 1
    return count


def routes(user):
    rules.operator(user)
    auto_end(user.org_id)
    with transaction() as c:
        runs = {r["route_id"]: rules.running(dict(r), user) for r in c.execute(text(
            "SELECT * FROM bus_runs WHERE org_id=:org AND status='running'"), {"org": user.org_id}).mappings()}
        return {"items": [dict(r) | {"stops": stops(c, r["id"]), "running": runs.get(r["id"])} for r in c.execute(text(
            "SELECT * FROM bus_routes WHERE org_id=:org ORDER BY id"), {"org": user.org_id}).mappings()]}


def start(user, route_id, direction):
    rules.operator(user)
    auto_end(user.org_id)
    with transaction() as c:
        route = c.scalar(text("SELECT id FROM bus_routes WHERE id=:id AND org_id=:org FOR UPDATE"),
                         {"id": route_id, "org": user.org_id})
        if route is None:
            raise ApiError(404, "NOT_FOUND")
        if c.scalar(text("SELECT EXISTS (SELECT 1 FROM bus_runs WHERE route_id=:id AND status='running')"), {"id": route_id}):
            raise ApiError(409, "INVALID_TRANSITION")
        run = rules.new(user, route_id, direction)
        c.execute(text("INSERT INTO bus_runs(id,org_id,route_id,direction,started_at,teacher_id) "
                       "VALUES (:id,:org_id,:route_id,:direction,:started_at,:teacher_id)"), run)
        return rules.summary(run)


def record(c, run, point, at):
    """지금 위치 하나를 받아 도착 표시·마지막 정류장 종료·5분 전 알림을 처리해요. 선생님 폰과 모의 운행이 같은 길을 타요."""
    c.execute(text("INSERT INTO bus_positions(org_id,run_id,latitude,longitude,recorded_at) "
                   "VALUES (:org_id,:run,:latitude,:longitude,:recorded_at)"),
              point | {"org_id": run["org_id"], "run": run["id"], "recorded_at": at})
    path, samples = stops(c, run["route_id"]), positions(c, run["id"])
    rules.advance(run, path, samples[-1])
    c.execute(text("UPDATE bus_runs SET stop_arrivals=CAST(:arrivals AS jsonb),progress=:progress WHERE id=:id"),
              {"id": run["id"], "arrivals": json.dumps(run["stop_arrivals"]), "progress": run["progress"]})
    if path and all(str(s["id"]) in run["stop_arrivals"] for s in path):
        end(c, run, "last_stop")
    org, run_id = run["org_id"], run["id"]
    for assignment in c.execute(text("SELECT a.* FROM bus_stop_children a JOIN bus_stops s ON s.id=a.stop_id "
        "WHERE s.route_id=:route AND a.direction=:direction"),
        {"route": run["route_id"], "direction": run["direction"]}).mappings():
        if not rules.due(run, path, samples, assignment["stop_id"]):
            continue
        inserted = c.scalar(text("INSERT INTO bus_run_alerts(org_id,run_id,child_id) VALUES (:org,:run,:child) "
            "ON CONFLICT DO NOTHING RETURNING child_id"), {"org": org, "run": run_id, "child": assignment["child_id"]})
        if inserted is None:
            continue
        event = c.execute(text("INSERT INTO events(org_id,actor_type,action,detail) "
            "VALUES (:org,'system','bus_arriving',jsonb_build_object('run_id',CAST(:run AS text))) RETURNING *"),
            {"org": org, "run": run_id}).mappings().one()
        for uid in c.scalars(text("SELECT u.id FROM child_guardians g JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id) "
            "WHERE g.child_id=:child AND g.org_id=:org AND u.role='parent' AND u.is_active"),
            {"child": inserted, "org": org}):
            enqueue(c, event, None, uid, "bus_arriving", dedupe_key=f"bus:{run_id}:{inserted}:{uid}")


def start_due():
    """시간표 시각이 된 노선을 저절로 출발시켜요. 하루 한 번, 휴원일·쉬는 요일·늦게 켜진 서버·이미 직접 시작한 노선은 건너뛰어요.
    휴원일은 HOLIDAYS와 그 원 선생님이 원 일정에서 확인한 쉬는 날(휴원·방학)이에요."""
    now = rules.now()
    if now.date() in settings.holidays:
        return 0
    count, closed = 0, {}
    with transaction() as c:
        for schedule in c.execute(text("SELECT * FROM bus_schedules WHERE enabled AND :day = ANY(weekdays) ORDER BY id"),
                                  {"day": now.isoweekday()}).mappings().all():
            departure = datetime.combine(now.date(), schedule["depart_at"], rules.KST)
            if not departure <= now < departure + timedelta(minutes=rules.BUS_LATE_START_MINUTES):
                continue
            if schedule["org_id"] not in closed:
                closed[schedule["org_id"]] = closed_spans(c, schedule["org_id"])
            if closed_on(now.date(), closed[schedule["org_id"]]):
                continue
            # 선생님의 [운행 시작]과 같은 노선 잠금을 잡아요. 일꾼이 둘이어도 (시간표, 날짜) 유일 제약이 하나만 남겨요.
            c.execute(text("SELECT id FROM bus_routes WHERE id=:route_id FOR UPDATE"), schedule)
            if c.scalar(text("SELECT EXISTS (SELECT 1 FROM bus_runs WHERE route_id=:route_id AND (status='running' "
                "OR (direction=:direction AND started_at>=:day)))"),
                dict(schedule) | {"day": datetime.combine(now.date(), time(), rules.KST)}):
                continue
            count += c.execute(text("INSERT INTO bus_runs(org_id,route_id,direction,started_at,teacher_id,schedule_id,service_date) "
                "VALUES (:org_id,:route_id,:direction,:now,:teacher_id,:id,:day) ON CONFLICT DO NOTHING"),
                dict(schedule) | {"now": now, "day": now.date()}).rowcount
    return count


def simulate():
    """저절로 출발한 운행만 지난 시간으로 자리를 계산해 넣어요. 선생님이 직접 시작한 운행은 건드리지 않아요."""
    now, count = rules.now(), 0
    with transaction() as c:
        for row in c.execute(text("SELECT * FROM bus_runs WHERE status='running' AND schedule_id IS NOT NULL "
                                  "ORDER BY id FOR UPDATE")).mappings().all():
            run = dict(row)
            latest = positions(c, run["id"])
            for point, at in rules.simulated(run, stops(c, run["route_id"]), latest[-1]["recorded_at"] if latest else None, now):
                if run["status"] != "running":
                    break
                record(c, run, point, at)
                count += 1
            run_audit.finished(c, run)
    return count


def update(user, run_id, body=None):
    rules.operator(user)
    auto_end(user.org_id)
    with transaction() as c:
        row = c.execute(text("SELECT * FROM bus_runs WHERE id=:id AND org_id=:org FOR UPDATE"),
                        {"id": run_id, "org": user.org_id}).mappings().one_or_none()
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        run = dict(row)
        rules.operator(user, run)
        if body is None:
            end(c, run, "manual")
        else:
            if run["status"] != "running":
                raise ApiError(409, "INVALID_TRANSITION")
            record(c, run, body.model_dump(), rules.now())
        run_audit.finished(c, run)
        return rules.summary(run)


def child(user, child_id):
    auto_end(user.org_id)
    with transaction() as c:
        row = c.scalar(text("SELECT id FROM children WHERE id=:id AND org_id=:org"), {"id": child_id, "org": user.org_id})
        if row is None:
            raise ApiError(404, "NOT_FOUND")
        if user.role != "parent" or not c.scalar(text("SELECT EXISTS (SELECT 1 FROM child_guardians "
            "WHERE child_id=:id AND user_id=:user AND org_id=:org)"), {"id": child_id, "user": user.id, "org": user.org_id}):
            raise ApiError(403, "FORBIDDEN")
        row = c.execute(text("SELECT r.*,a.stop_id FROM bus_runs r JOIN bus_stops s ON s.route_id=r.route_id "
            "JOIN bus_stop_children a ON a.stop_id=s.id AND a.direction=r.direction "
            "WHERE r.org_id=:org AND a.child_id=:id AND r.status='running' "
            "ORDER BY r.started_at DESC,r.id DESC LIMIT 1 FOR SHARE OF r"),
            {"org": user.org_id, "id": child_id}).mappings().one_or_none()
        if row:
            return rules.view(row, stops(c, row["route_id"]), positions(c, row["id"]), row["stop_id"])
        ride = rules.next_ride(c.execute(text("SELECT s.route_id,a.stop_id,a.direction,t.weekdays,t.depart_at "
            "FROM bus_stop_children a JOIN bus_stops s ON s.id=a.stop_id "
            "LEFT JOIN bus_schedules t ON t.route_id=s.route_id AND t.direction=a.direction AND t.enabled "
            "WHERE a.child_id=:id AND s.org_id=:org ORDER BY s.route_id"), {"id": child_id, "org": user.org_id}).mappings().all(),
            closed_spans(c, user.org_id))
        return rules.waiting(stops(c, ride["route_id"]) if ride else [], ride)
