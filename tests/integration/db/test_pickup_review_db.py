"""[TEST] 하원 안내 검토(3·5·10·11번)의 DB 전용 경로(순서·형제/분리·SQL 생략·경합) 시험."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import event, text

from app import backend
from app.core import config, db, jobs, pickup_notice as policy
from app.core.schedule import KST
from app.mock import seed
from app.modules.daily_notes import care_service
from app.modules.requests import care_read, commands, pickup_notice, runner
from tests.integration.db.test_care_read import Reader, login, run_note, submit

BASE = "/api/v1"


def test_request_actions_enqueue_pickup_notice_after_dispatch_and_care_read(db_client, seeded_db, monkeypatch):
    """[TEST] 3번: create·message·update_care 모두 요청 처리(dispatch_if_a/care_read) 뒤에 하원 대조가 실행돼요."""
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")

    order = []

    def fake_dispatch(job, key, tasks):
        tasks.add_task(lambda: order.append(f"dispatch:{job}:{key}"))

    def fake_read(rid, *, mode="db", **kw):
        order.append(f"pickup:{rid}")
        return True

    monkeypatch.setattr(jobs, "dispatch", fake_dispatch)
    monkeypatch.setattr(pickup_notice, "read", fake_read)

    today = datetime.now(KST).date()
    tomorrow = today + timedelta(days=1)
    res = db_client.post(
        BASE + "/requests",
        headers=login(db_client, "parent01"),
        json={
            "client_request_id": str(uuid4()),
            "child_id": str(seed.CHILD),
            "type": "pickup",
            "body": "[TEST] 엄마가 데리러 가요",
            "pickup_guardian_id": str(seed.PARENT),
            "care_dates": [str(today), str(tomorrow)],
        },
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    dispatch_indices = [i for i, item in enumerate(order) if item.startswith("dispatch:")]
    pickup_indices = [i for i, item in enumerate(order) if item.startswith("pickup:")]
    assert len(dispatch_indices) == 2 and len(pickup_indices) == 2
    assert max(dispatch_indices) < min(pickup_indices), order

    # message도 dispatch_if_a 뒤에 pickup_notice
    order.clear()
    res = db_client.post(
        f"{BASE}/requests/{rid}/messages",
        headers=login(db_client, "parent01"),
        json={"body": "[TEST] 아빠가 가요", "all_days": True},
    )
    assert res.status_code == 201, res.text
    dispatch_indices = [i for i, item in enumerate(order) if item.startswith("dispatch:")]
    pickup_indices = [i for i, item in enumerate(order) if item.startswith("pickup:")]
    assert len(dispatch_indices) == 2 and len(pickup_indices) == 2
    assert max(dispatch_indices) < min(pickup_indices), order

    # update_care도 dispatch_if_a 뒤에 pickup_notice
    order.clear()
    res = db_client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=login(db_client, "parent01"),
        json={"version": 2, "pickup_guardian_id": None, "pickup_name": "[TEST] 할머니", "pickup_relation": "할머니"},
    )
    assert res.status_code == 200, res.text
    assert order == [f"dispatch:request:{rid}", f"pickup:{rid}"], order


def test_pickup_notice_failure_does_not_stop_legacy_care_read(db_client, seeded_db, monkeypatch):
    """[TEST] 3번: legacy 모드에서도 care_read가 먼저 돌고, pickup_notice 예외가 다른 작업을 멈추지 않아요."""
    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")

    order = []
    monkeypatch.setattr(care_read, "read_care", lambda rid: order.append(f"care_read:{rid}") or True)

    def boom(rid, *, mode="db", **kw):
        order.append(f"pickup:{rid}")
        raise RuntimeError("[TEST] unexpected")

    monkeypatch.setattr(pickup_notice, "read", boom)

    res = db_client.post(
        BASE + "/requests",
        headers=login(db_client, "parent01"),
        json={
            "client_request_id": str(uuid4()),
            "child_id": str(seed.CHILD),
            "type": "pickup",
            "body": "[TEST] 할머니가 데리러 가요",
        },
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    assert order == [f"care_read:{rid}", f"pickup:{rid}"], order


def test_sibling_copy_and_care_split_trigger_pickup_notice_immediately(db_client, seeded_db, monkeypatch):
    """[TEST] 5번: 형제 복사(legacy·A)와 분리 요청(create_care_split)의 하원도 주기 점검 전에 바로 대조돼요."""
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    noeul, bada = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER

    # 1) legacy care_read -> copy_to_sibling
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    seen_ids = []

    def fake_pickup_read(rid, *, mode="db", **kw):
        seen_ids.append(str(rid))
        return True

    monkeypatch.setattr(pickup_notice, "read", fake_pickup_read)
    res = db_client.post(
        BASE + "/requests",
        headers=login(db_client, "parent02"),
        json={
            "client_request_id": str(uuid4()),
            "child_id": str(noeul),
            "type": "pickup",
            "body": "[TEST] 노을이랑 바다 둘 다 할머니가 데리러 가요",
        },
    )
    assert res.status_code == 202, res.text
    rid = res.json()["request"]["id"]
    seen_ids.clear()

    reader = Reader({"pickup_relation": "할머니", "for_children": ["노을", "바다"], "other_child": False})
    assert care_read.read_care(UUID(rid), reader) is True
    with seeded_db.connect() as conn:
        sibling_id = conn.scalar(
            text("SELECT id FROM requests WHERE child_id=:child AND care_detail->>'copied_from'=:src"),
            {"child": bada, "src": rid},
        )
    assert sibling_id is not None
    assert str(sibling_id) in seen_ids

    # 2) care-split 요청이 runner.run_request를 마치면 하원 대조가 바로 돌아요.
    seen_ids.clear()
    with seeded_db.begin() as conn:
        split_id = conn.scalar(
            text(
                "INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,title,care_detail,care_date) "
                "VALUES (:org,:cls,:child,:parent,:key,'pickup','[TEST] 엄마가 가요','[TEST] 엄마가 가요',"
                "'{\"pickup_name\":\"김아빠\",\"pickup_relation\":\"father\"}'::jsonb,CURRENT_DATE) RETURNING id"
            ),
            {"org": seed.ORG, "cls": seed.CLASS_STAR, "child": seed.CHILD, "parent": seed.PARENT, "key": f"care-split:{uuid4()}"},
        )
    monkeypatch.setattr("app.modules.orchestration.entry.run_source", lambda *a, **kw: True)
    monkeypatch.setattr("app.modules.requests.last_word.read", lambda *a, **kw: None)
    runner.run_request(split_id)
    assert str(split_id) in seen_ids


def test_sweep_sql_skips_already_terminal_pickup_requests(db_client, seeded_db, monkeypatch):
    """[TEST] 10번: 이미 대조가 끝난 하원은 SQL에서 먼저 걸러 이력·글 조회를 생략해요."""
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    # 기존 시드 열린 하원은 지난 날로 밀어 시험 요청만 남겨요.
    yesterday = datetime.now(KST).date() - timedelta(days=1)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE requests SET care_date=:day WHERE type='pickup'"), {"day": yesterday})

    rid = submit(
        db_client,
        "pickup",
        "[TEST] 엄마가 데리러 가요",
        pickup_guardian_id=str(seed.PARENT),
        care_date=str(datetime.now(KST).date() + timedelta(days=1)),
    )
    assert pickup_notice.read(UUID(rid), model=Reader({"differs": True, "person": "엄마"}), mode="db") is True
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")

    queries = []

    def queried(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(db.get_engine(), "before_cursor_execute", queried)
    try:
        assert pickup_notice.sweep(mode="db") == 0
    finally:
        event.remove(db.get_engine(), "before_cursor_execute", queried)
    # 이미 끝난 하원뿐이면 requests 1 SELECT만으로 끝나고 events/request_messages를 읽지 않아요.
    assert len(queries) == 1, queries


def test_care_read_does_not_discard_filled_pickup_name_when_pickup_notice_writes_concurrently(
    db_client, seeded_db, monkeypatch
):
    """[TEST] 11번: care_read가 AI를 기다리는 사이 pickup_notice가 care_detail에 기록해도 AI가 채운 이름이 버려지지 않아요."""
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    day = datetime.now(KST).date() + timedelta(days=1)

    # 1) legacy care_read 경로
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    rid = submit(db_client, "pickup", "[TEST] 내일 할머니 김영숙이 데리러 가요", pickup_relation="할머니")

    class RacingReader(Reader):
        def json(self, system, user):
            with seeded_db.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE requests SET care_detail=jsonb_set(care_detail,:path,CAST(:val AS jsonb)) WHERE id=:id"
                    ),
                    {"path": [policy.READ], "val": json.dumps({"state": "reading", "run_id": "r1"}), "id": rid},
                )
            return super().json(system, user)

    reader = RacingReader({"pickup_name": "김영숙", "care_date": str(day)})
    assert care_read.read_care(UUID(rid), reader) is True
    with seeded_db.connect() as conn:
        req = commands.get_request(conn, seed.ORG, UUID(rid))
    assert req["care_detail"]["pickup_name"] == "김영숙"
    assert req["care_date"] == day

    # 2) A 경로 (care_service.prepare_care / review_care)
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    rid_a = submit(db_client, "pickup", "[TEST] 내일 할머니 김영숙이 데리러 가요", pickup_relation="할머니")

    class RacingAgent(Reader):
        def json(self, system, user):
            with seeded_db.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE requests SET care_detail=jsonb_set(care_detail,:path,CAST(:val AS jsonb)) WHERE id=:id"
                    ),
                    {"path": [policy.READ], "val": json.dumps({"state": "reading", "run_id": "r2"}), "id": rid_a},
                )
            return super().json(system, user)

    agent = RacingAgent({"pickup_name": "김영숙", "care_date": str(day)})
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda *a, **kw: agent)
    result = run_note(rid_a)
    assert not isinstance(result, care_service.SupersededCare)
    with seeded_db.connect() as conn:
        req_a = commands.get_request(conn, seed.ORG, UUID(rid_a))
    assert req_a["care_detail"]["pickup_name"] == "김영숙"
    assert req_a["care_date"] == day
