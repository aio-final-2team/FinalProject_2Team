"""시간표대로 저절로 출발하는 모의 운행과, 정류장 줄 위 버스 자리를 확인해요."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core import bus as rules, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.bus import bus

WED = datetime(2026, 12, 23, tzinfo=KST)  # 수요일


@pytest.fixture
def clock(seeded_db, monkeypatch):
    now = [WED.replace(hour=8, minute=19)]
    monkeypatch.setattr(rules, "now", lambda: now[0])
    return now


def runs(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text("SELECT * FROM bus_runs ORDER BY started_at")).mappings()]


def at(clock, hour, minute, second=0):
    clock[0] = WED.replace(hour=hour, minute=minute, second=second)


def test_schedule_starts_one_run_on_time_even_if_called_twice(seeded_db, clock):
    assert bus.start_due() == 0 and runs(seeded_db) == []
    at(clock, 8, 20)
    assert bus.start_due() == 1
    assert bus.start_due() == 0
    [run] = runs(seeded_db)
    assert (run["direction"], run["teacher_id"], run["service_date"]) == ("inbound", seed.TEACHER_AIDE, WED.date())
    assert run["schedule_id"] == seed.BUS_SCHEDULES[0]["id"] and run["status"] == "running"
    listed = next(r for r in bus.routes(users.get_user(seed.TEACHER_AIDE))["items"] if r["id"] == seed.BUS_ROUTE)
    assert listed["running"]["id"] == run["id"] and listed["running"]["mine"] is False  # 화면이 폰 위치를 섞지 않게
    # 일꾼 둘이 같은 순간에 넣어도 하루 하나만 남아요.
    with seeded_db.begin() as c, pytest.raises(IntegrityError):
        c.execute(text("UPDATE bus_runs SET status='ended',ended_at=now() WHERE id=:id"), run)
        c.execute(text("INSERT INTO bus_runs(org_id,route_id,direction,teacher_id,schedule_id,service_date) "
                       "VALUES (:org_id,:route_id,'inbound',:teacher_id,:schedule_id,:service_date)"), run)


def close_org(engine, start, end=None, org=seed.ORG, by=seed.TEACHER):
    # 선생님이 원 일정에서 확인한 쉬는 날이에요(POST /calendar/events closed=true가 남기는 행).
    doc = uuid4()
    with engine.begin() as c:
        c.execute(text("INSERT INTO documents(id,org_id,title,doc_type,visibility,source,status,ingest_status,content_sha256) "
                       "VALUES (:doc,:org,'[TEST] 겨울방학 안내','notice','all','uploaded','active','succeeded',:sha)"),
                  {"doc": doc, "org": org, "sha": str(doc)})
        c.execute(text("INSERT INTO org_events(org_id,document_id,title,date,end_date,closed,confirmed_by) "
                       "VALUES (:org,:doc,'겨울방학',:start,:end,true,:by)"),
                  {"org": org, "doc": doc, "start": start, "end": end, "by": by})


@pytest.mark.parametrize("off", ["holiday", "confirmed", "weekday", "disabled"])
def test_schedule_skips_closed_days_and_disabled(seeded_db, clock, monkeypatch, off):
    at(clock, 8, 21)
    if off == "holiday":
        monkeypatch.setattr(bus, "settings", replace(bus.settings, holidays=(WED.date(),)))
    elif off == "confirmed":  # 시연 원 겨울방학처럼 선생님이 확인한 방학 날에도 버스가 저절로 뜨지 않아요
        close_org(seeded_db, WED.date() - timedelta(days=2), WED.date() + timedelta(days=8))
    elif off == "weekday":
        with seeded_db.begin() as c:
            c.execute(text("UPDATE bus_schedules SET weekdays='{1,2,4,5}'"))
    else:
        with seeded_db.begin() as c:
            c.execute(text("UPDATE bus_schedules SET enabled=false"))
    assert bus.start_due() == 0 and runs(seeded_db) == []


@pytest.mark.parametrize("ended", [False, True])
def test_schedule_skips_route_teacher_already_started_today(seeded_db, clock, ended):
    teacher = users.get_user(seed.TEACHER)
    manual = bus.start(teacher, seed.BUS_ROUTE, "inbound")
    if ended:
        bus.update(teacher, manual["id"])
    at(clock, 8, 20)
    assert bus.start_due() == 0
    assert [r["id"] for r in runs(seeded_db)] == [manual["id"]]


def test_schedule_does_not_catch_up_after_late_boot(seeded_db, clock):
    at(clock, 8, 30)  # 출발 08:20에서 10분 지남
    assert bus.start_due() == 0
    at(clock, 17, 0)  # 등원·하원(16:50) 둘 다 놓쳤어도 몰아서 띄우지 않아요
    assert bus.start_due() == 0 and runs(seeded_db) == []
    at(clock, 16, 59, 59)
    assert bus.start_due() == 1 and runs(seeded_db)[0]["direction"] == "outbound"


def test_simulated_run_moves_forward_even_with_missed_ticks_and_ends_at_last_stop(seeded_db, clock, monkeypatch):
    parent = users.get_user(seed.PARENT)
    teacher = users.get_user(seed.TEACHER)
    other_route = uuid4()
    with seeded_db.begin() as c:
        c.execute(text("INSERT INTO bus_routes(id,org_id,name) VALUES (:id,:org,'[TEST] 직접 운행')"),
                  {"id": other_route, "org": seed.ORG})
        c.execute(text("INSERT INTO bus_stops(org_id,route_id,stop_order,name,latitude,longitude) "
                       "VALUES (:org,:route,1,'[TEST] 하나',37.5,127.0)"), {"org": seed.ORG, "route": other_route})
    manual = bus.start(teacher, other_route, "inbound")
    at(clock, 8, 20)
    assert bus.start_due() == 1
    seen, arrivals = [], []
    for step in (0, 1, 2, 4, 5, 8, 9, 10, 13):  # 3·6·7·11·12분째는 주기가 빠졌어요
        clock[0] = WED.replace(hour=8, minute=20) + timedelta(minutes=step, seconds=1)
        bus.simulate()
        state = bus.child(parent, seed.CHILD)
        if not state["running"]:
            break
        seen.append(state["progress"])
        arrivals.append(sum(s["arrived_at"] is not None for s in state["stops"]))
    assert seen == sorted(seen) and arrivals == sorted(arrivals) and seen[0] is not None
    assert len(set(seen)) > 3
    [auto] = [r for r in runs(seeded_db) if r["schedule_id"]]
    assert auto["status"] == "ended" and len(auto["stop_arrivals"]) == len(seed.BUS_STOPS)
    times = [auto["stop_arrivals"][str(s["id"])] for s in seed.BUS_STOPS]
    assert times == sorted(times)
    with seeded_db.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM bus_positions WHERE run_id=:id"), {"id": manual["id"]}) == 0
        # 직접 시작한 운행은 모의 위치가 없어 도착 표시도 없어요(위치가 없어 10분 뒤 기존 규칙으로만 끝나요).
        assert c.scalar(text("SELECT stop_arrivals FROM bus_runs WHERE id=:id"), {"id": manual["id"]}) == {}
        assert c.scalar(text("SELECT count(*) FROM notifications WHERE kind='bus_arriving'")) > 0


def test_parent_view_lists_stops_without_ids_or_coordinates_and_same_eta(seeded_db, clock):
    parent = users.get_user(seed.PARENT)
    at(clock, 8, 20)
    bus.start_due()
    assert bus.child(parent, seed.CHILD)["progress"] is None  # 아직 위치 전
    clock[0] += timedelta(minutes=2, seconds=10)
    bus.simulate()
    state = bus.child(parent, seed.CHILD)
    assert state["direction"] == "inbound"
    assert [s["name"] for s in state["stops"]] == [s["name"] for s in seed.BUS_STOPS]
    assert [s["mine"] for s in state["stops"]] == [i == 3 for i in range(len(seed.BUS_STOPS))]
    assert all(set(s) == {"name", "arrived_at", "estimated_arrival_at", "mine"} for s in state["stops"])
    mine = next(s for s in state["stops"] if s["mine"])
    assert mine["estimated_arrival_at"] == state["estimated_arrival_at"] and mine["arrived_at"] is None
    assert 1 <= state["progress"] < 2
    flat = repr(state)
    assert "latitude" not in flat and "longitude" not in flat
    assert all(str(s["id"]) not in flat for s in seed.BUS_STOPS) and str(seed.CHILD_OTHER) not in flat


def test_schedule_and_runs_stay_inside_their_org(seeded_db, clock):
    other = uuid4()
    with seeded_db.begin() as c:
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] 다른 원')"), {"id": other})
        for column, value in (("route_id", seed.BUS_ROUTE), ("teacher_id", seed.TEACHER_AIDE)):
            values = {"org": other, "route_id": uuid4(), "teacher_id": uuid4(), column: value}
            with pytest.raises(IntegrityError), c.begin_nested():
                c.execute(text("INSERT INTO bus_schedules(org_id,route_id,direction,weekdays,depart_at,teacher_id) "
                               "VALUES (:org,:route_id,'inbound','{3}','08:20',:teacher_id)"), values)
    at(clock, 8, 20)
    assert bus.start_due() == 1
    assert {r["org_id"] for r in runs(seeded_db)} == {seed.ORG}


def test_lunar_new_year_table_prevents_automatic_bus_without_env(seeded_db, clock, monkeypatch):
    from app.core.config import load_settings
    monkeypatch.delenv("HOLIDAYS", raising=False)
    monkeypatch.setattr(bus, "settings", load_settings())
    clock[0] = datetime(2026, 2, 16, 8, 20, tzinfo=KST)
    assert bus.start_due() == 0 and runs(seeded_db) == []
    clock[0] = datetime(2026, 2, 19, 8, 20, tzinfo=KST)
    assert bus.start_due() == 1
