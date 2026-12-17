"""운행 행을 잠그고 위치·중복 알림·종료 삭제를 같은 트랜잭션에 저장해요."""

from app.core.pii_fields import event_write
import json

from sqlalchemy import text

from app.modules.bus import run_audit
from app.core import bus as rules
from app.core.db import bus_transaction as transaction
from app.core.errors import ApiError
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
    # 같은 운행의 삭제 검사와 완료 이력을 함께 남겨요.
    detail = {"run_id": str(run["id"]), "reason": reason}
    remaining = c.scalar(text("SELECT count(*) FROM bus_positions WHERE run_id=:id"), run)
    for action, data in (("checked", detail | {"remaining_position_count": remaining}), ("completed", detail)):
        event_write(c, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail)
            VALUES (:org_id,'system',:action,CAST(:detail AS jsonb),:secure_detail)""",
            run | {"action": action, "detail": json.dumps(data)})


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
        return {"items": [dict(r) | {"stops": stops(c, r["id"])} for r in c.execute(text(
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
            c.execute(text("INSERT INTO bus_positions(org_id,run_id,latitude,longitude,recorded_at) "
                           "VALUES (:org,:run,:latitude,:longitude,:recorded_at)"),
                      body.model_dump() | {"org": user.org_id, "run": run_id, "recorded_at": rules.now()})
            path, samples = stops(c, run["route_id"]), positions(c, run_id)
            rules.advance(run, path, samples[-1])
            c.execute(text("UPDATE bus_runs SET stop_arrivals=CAST(:arrivals AS jsonb) WHERE id=:id"),
                      {"id": run_id, "arrivals": json.dumps(run["stop_arrivals"])})
            if path and all(str(s["id"]) in run["stop_arrivals"] for s in path):
                end(c, run, "last_stop")
            for assignment in c.execute(text("SELECT a.* FROM bus_stop_children a JOIN bus_stops s ON s.id=a.stop_id "
                "WHERE s.route_id=:route AND a.direction=:direction"),
                {"route": run["route_id"], "direction": run["direction"]}).mappings():
                if not rules.due(run, path, samples, assignment["stop_id"]):
                    continue
                inserted = c.scalar(text("INSERT INTO bus_run_alerts(org_id,run_id,child_id) VALUES (:org,:run,:child) "
                    "ON CONFLICT DO NOTHING RETURNING child_id"),
                    {"org": user.org_id, "run": run_id, "child": assignment["child_id"]})
                if inserted is None:
                    continue
                event = event_write(c, """INSERT INTO events(org_id,actor_type,action,detail,secure_detail) VALUES (:org,'system','bus_arriving',CAST(:detail AS jsonb),:secure_detail) RETURNING id,org_id,request_id,card_id,actor_type,actor_id,agent_name,action,from_status,to_status,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail,created_at,daily_note_id""", {"org": user.org_id, "run": run_id, "detail": json.dumps({"run_id": str(run_id)})}, returning=True).mappings().one()
                for uid in c.scalars(text("SELECT u.id FROM child_guardians g JOIN users u ON (u.id,u.org_id)=(g.user_id,g.org_id) "
                    "WHERE g.child_id=:child AND g.org_id=:org AND u.role='parent' AND u.is_active"),
                    {"child": inserted, "org": user.org_id}):
                    key = f"bus:{run_id}:{inserted}:{uid}"
                    enqueue(c, event, None, uid, "bus_arriving", dedupe_key=key)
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
        return rules.view(row, stops(c, row["route_id"]), positions(c, row["id"]), row["stop_id"]) if row else {"running": False}
