"""[TEST] 인계자 대조의 돈·차례·날짜·현재 글 경계를 mock과 DB에서 검사해요."""

from datetime import datetime, timedelta
from uuid import UUID
import json
import pytest
from sqlalchemy import text
from agents.llm import ModelError
from app.core.db import transaction
from app.core.schedule import KST
from app.mock import seed, store
from tests.integration.api import test_pickup_notice as old
from tests.integration.api.helpers import BASE

care_backend = old.care_backend
registered_father = old.registered_father
Reader, read, shown = old.Reader, old.read, old.shown


def pickup(client, parent, **extra):
    from app.core.pickup_notice import now

    return old.pickup(
        client,
        parent,
        **{"care_date": str(now().date() + timedelta(days=1)), "body": "[TEST] 엄마가 데리러 가요", **extra},
    )


@pytest.fixture
def clock(monkeypatch):
    from app.core import pickup_notice as policy

    value = [datetime.now(KST)]
    monkeypatch.setattr(policy, "now", lambda: value[0], raising=False)
    monkeypatch.setattr(store, "now", lambda: value[0])

    def advance(seconds=61):
        value[0] += timedelta(seconds=seconds)

    return value, advance


def saved(rid, mode, **change):
    if mode == "mock":
        req = store.state().requests[UUID(rid)]
        for k, v in change.items():
            setattr(req, k, v)
        return req.care_detail
    with transaction() as conn:
        for k, v in change.items():
            assert k in ("care_date", "created_at", "care_detail")
            conn.execute(
                text(
                    f"UPDATE requests SET {k}="
                    + ("CAST(:value AS jsonb)" if k == "care_detail" else ":value")
                    + " WHERE id=:id"
                ),
                {"id": rid, "value": json.dumps(v) if k == "care_detail" else v},
            )
        return conn.scalar(text("SELECT care_detail FROM requests WHERE id=:id"), {"id": rid})


@pytest.mark.parametrize("answer", [{"differs": None, "person": None}, {"differs": None}])
def test_null_is_a_finished_answer_and_not_an_endless_retry(client, parent, teacher, care_backend, clock, answer):
    rid = pickup(client, parent)
    reader = Reader()
    reader.answer = answer
    assert read(rid, reader, care_backend)
    clock[1](600)
    assert not read(rid, reader, care_backend) and reader.calls == 1
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "unclear"


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"differs": True, "person": "없는 사람"},
        ModelError("[TEST] bad JSON", format=True),
        ModelError("[TEST] name restore", error_type="name_restore"),
    ],
)
def test_bad_answers_stop_after_three_and_a_new_version_gets_its_own_budget(
    client, parent, teacher, care_backend, clock, answer
):
    rid = pickup(client, parent)
    reader = Reader()
    reader.answer = answer
    for _ in range(5):
        read(rid, reader, care_backend)
        clock[1](1200)
    assert reader.calls == 3
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "unclear"
    response = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 1, "care_date": str(clock[0][0].date() + timedelta(days=3))},
    )
    assert response.status_code == 200
    reader.answer = {"differs": False, "person": "엄마"}
    assert read(rid, reader, care_backend) and reader.calls == 4


def test_connection_failure_cools_down_but_does_not_consume_the_bad_answer_budget(
    client, parent, teacher, care_backend, clock
):
    rid = pickup(client, parent)
    reader = Reader()
    reader.answer = ModelError("[TEST] connection")
    for _ in range(4):
        assert not read(rid, reader, care_backend)
        before = reader.calls
        assert not read(rid, reader, care_backend) and reader.calls == before
        clock[1](1200)
    reader.answer = {"differs": False, "person": "엄마"}
    assert read(rid, reader, care_backend) and reader.calls == 5


@pytest.mark.parametrize("day", ["past", "unknown"])
def test_past_and_undated_requests_do_not_call_ai_or_show_unread_warnings(
    client, parent, teacher, care_backend, clock, day
):
    rid = pickup(client, parent)
    if day == "past":
        saved(rid, care_backend, care_date=clock[0][0].date() - timedelta(days=1))
    else:
        detail = saved(rid, care_backend)
        saved(
            rid,
            care_backend,
            care_date=None,
            care_detail={**detail, "split_date_unclear": True, "care_checks": ["date"]},
        )
    reader = Reader()
    clock[1](600)
    assert not read(rid, reader, care_backend) and reader.calls == 0
    assert shown(client, teacher, rid)["pickup_notice"] is None
    if day == "unknown":
        assert shown(client, teacher, rid)["care_date"] is None
        day = clock[0][0].date() + timedelta(days=1)
        response = client.patch(
            f"{BASE}/requests/{rid}/care", headers=parent, json={"version": 1, "care_date": str(day)}
        )
        assert response.status_code == 200, response.text
        assert read(rid, reader, care_backend) and reader.calls == 1


def test_new_requests_wait_a_minute_before_the_unread_warning_but_real_answers_show_at_once(
    client, parent, teacher, care_backend, clock, monkeypatch
):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr("app.modules.requests.pickup_notice.enqueue", lambda *a, **kw: None)
    rid = pickup(client, parent)
    saved(rid, care_backend, created_at=clock[0][0])
    assert shown(client, teacher, rid)["pickup_notice"] is None
    clock[1](61)
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "pending"
    assert read(rid, Reader(True, "엄마"), care_backend)
    assert shown(client, teacher, rid)["pickup_notice"]["state"] == "different"
    response = client.patch(
        f"{BASE}/requests/{rid}/care",
        headers=parent,
        json={"version": 1, "care_date": str(clock[0][0].date() + timedelta(days=3))},
    )
    assert response.status_code == 200
    # DB의 실제 시각 대신, 이 시험에서 앞으로 보낸 시계로 수정 순간도 맞춰요.
    if care_backend == "db":
        with transaction() as conn:
            conn.execute(
                text("UPDATE events SET created_at=:at WHERE request_id=:id AND action='care_updated'"),
                {"at": clock[0][0], "id": rid},
            )
    assert shown(client, teacher, rid)["pickup_notice"] is None


def test_sweep_orders_first_reads_by_pickup_day_and_time_then_moves_past_failed_requests(
    client, parent, teacher, care_backend, clock, monkeypatch
):
    from app.modules.requests import pickup_notice

    yesterday = clock[0][0].date() - timedelta(days=1)
    if care_backend == "mock":
        for req in store.state().requests.values():
            if req.type == "pickup":
                req.care_date = yesterday
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE requests SET care_date=:day WHERE type='pickup'"), {"day": yesterday})
    ids = [pickup(client, parent, pickup_time=t) for t in ["17:00", "09:00", "10:00", "11:00", "12:00", "13:00"]]
    seen = []
    original = pickup_notice.read

    def attempt(rid, **kw):
        seen.append(str(rid))
        return original(rid, model=failed, **kw)

    failed = Reader()
    failed.answer = ModelError("[TEST] connection")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(pickup_notice, "read", attempt)
    pickup_notice.sweep(limit=5, mode=care_backend)
    assert seen[:5] == ids[1:]
    seen.clear()
    clock[1](600)
    pickup_notice.sweep(limit=5, mode=care_backend)
    assert seen[0] == ids[0]


def test_appended_parent_message_without_version_discards_old_answer(client, parent, teacher, care_backend, clock):
    rid = pickup(client, parent)

    def append():
        if care_backend == "mock":
            store.state().messages.append(
                store.Message(store.state().next_int(), UUID(rid), "user", seed.PARENT, "[TEST] 아빠가 가요")
            )
        else:
            with transaction() as conn:
                conn.execute(
                    text(
                        "INSERT INTO request_messages(org_id,request_id,sender_type,sender_id,body) VALUES (:org,:rid,'user',:parent,'[TEST] 아빠가 가요')"
                    ),
                    {"org": seed.ORG, "rid": rid, "parent": seed.PARENT},
                )

    assert not read(rid, Reader(True, "엄마", append), care_backend)
    assert not (saved(rid, care_backend).get("pickup_text_check") or {}).get("differs")


def test_sweep_collects_candidates_in_one_batch(client, parent, care_backend, clock, monkeypatch):
    from app.modules.requests import pickup_notice
    from app.core import db
    from sqlalchemy import event

    for _ in range(6):
        pickup(client, parent)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(pickup_notice, "read", lambda *a, **kw: False)
    queries = []

    def queried(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    if care_backend == "db":
        event.listen(db.get_engine(), "before_cursor_execute", queried)
    try:
        pickup_notice.sweep(mode=care_backend)
    finally:
        if care_backend == "db":
            event.remove(db.get_engine(), "before_cursor_execute", queried)
    assert len(queries) == (3 if care_backend == "db" else 0)


def test_an_inflight_attempt_is_not_called_twice_and_an_expired_attempt_cannot_overwrite_its_replacement(
    client, parent, teacher, care_backend, clock
):
    rid = pickup(client, parent)
    nested = Reader(False, "엄마")

    def during():
        assert not read(rid, nested, care_backend) and nested.calls == 0
        clock[1](61)
        assert read(rid, nested, care_backend)

    assert not read(rid, Reader(True, "엄마", during), care_backend)
    assert nested.calls == 1 and shown(client, teacher, rid)["pickup_notice"] is None


def test_bus_method_is_compared_without_person_fields_and_invalidates_a_person_answer():
    from agents.ask import About
    from app.core import pickup_notice as policy
    from app.modules.requests import pickup_notice

    at = policy.now()
    current = dict(
        version=1,
        care_date=at.date(),
        pickup_guardian_id=None,
        pickup_name=None,
        pickup_relation=None,
        pickup_method="bus",
    )
    assert policy.eligible(current, at)
    assert policy.token(current) != policy.token({**current, "pickup_method": "person"})

    class Model:
        def json(self, system, user):
            assert json.loads(user)["selected_method"] == "bus"
            return {"differs": True, "person": "엄마"}

    answer = pickup_notice.propose(
        current, [dict(id=1, body="[TEST] 엄마가 데리러 가요", created_at=at)], About(), Model()
    )
    assert answer == {"differs": True, "person": "엄마"}


def test_sweep_time_budget_is_kept_even_if_every_model_attempt_fails(client, parent, care_backend, clock, monkeypatch):
    from app.modules.requests import pickup_notice

    for _ in range(6):
        pickup(client, parent)
    elapsed = [0.0]
    seen = []

    def failed(*args, **kw):
        seen.append(args[0])
        elapsed[0] += 30.0
        return False

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(pickup_notice, "monotonic", lambda: elapsed[0])
    monkeypatch.setattr(pickup_notice, "read", failed)
    assert pickup_notice.sweep(limit=10, mode=care_backend, budget_seconds=45) == 0
    assert len(seen) == 2
