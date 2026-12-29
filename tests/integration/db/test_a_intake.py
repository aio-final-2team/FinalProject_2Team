"""[TEST] 접수·추가 글·후속 연결의 저장 경계와 부모 스트림."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from inspect import getmembers, isfunction, signature
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from agents.graphs.dispatch import dispatch
from app.core import config, db
from app.core.errors import ApiError
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RequestPorts, Scope, WorkItem
from app.modules.requests import commands, ports, streams
from tests.integration.db.test_cards import BASE, auth

URL = BASE + "/requests"
ORG = seed.ORG


def test_owner_contract():
    for name, method in getmembers(RequestPorts, isfunction):
        if not name.startswith("_"):
            expected = signature(method)
            assert signature(getattr(commands, name)) == expected.replace(parameters=list(expected.parameters.values())[1:])


@pytest.fixture
def submit(db_client, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    headers = auth(seed.PARENT)

    def post(**data):
        payload = dict(client_request_id=str(uuid4()), type="inquiry", body="[TEST] 식단은? 준비물은?",
                       child_id=str(seed.CHILD))
        return db_client.post(URL, headers=headers, json=payload | data)
    return post


def dispatches(conn, rid):
    return conn.execute(text("""
        SELECT * FROM agent_dispatch WHERE source_kind='request' AND source_id=:rid ORDER BY input_version
    """), {"rid": str(rid)}).mappings().all()


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_intake_two_questions_and_retry(submit, seeded_db, monkeypatch, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    key = str(uuid4())
    response = submit(client_request_id=key)
    assert response.status_code == 202, response.text
    rid = response.json()["request"]["id"]
    assert response.json() == {"request": dict(id=rid, status="received", stream_url=f"{URL}/{rid}/stream")}
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy" if design == "a" else "a"))
    retry = submit(client_request_id=key)
    assert retry.status_code == 200 and retry.json()["request"]["id"] == rid
    with seeded_db.connect() as conn:
        rows = dispatches(conn, rid)
        if design == "legacy":
            assert not rows and retry.json()["request"]["status"] == "awaiting_review"
        else:
            row, = rows
            assert row["seq"] is None and row["status"] == "open" and row["child_id"] == seed.CHILD
            assert row["teacher_id"] == seed.TEACHER
            assert row["input_version"] == ports.messages(conn, ORG, UUID(rid))[0]["id"]
            assert retry.json() == response.json()


def test_enqueue_failure_rolls_back_intake(submit, seeded_db, monkeypatch):
    enqueue = store.enqueue
    sources = []

    def fail(conn, org, incident):
        enqueue(conn, org, incident)
        sources.append(incident.source_id)
        assert dispatches(conn, incident.source_id) and ports.messages(conn, org, incident.source_id)
        raise RuntimeError("[TEST] 배정 뒤 실패")

    monkeypatch.setattr(store, "enqueue", fail)
    assert submit().status_code == 500
    with seeded_db.connect() as conn:
        rid, = sources
        assert not dispatches(conn, rid) and not ports.messages(conn, ORG, rid)
        with pytest.raises(LookupError):
            ports.get_request(conn, ORG, rid)


def test_concurrent_retry(submit, seeded_db):
    key, barrier = str(uuid4()), Barrier(2)

    def send(_):
        barrier.wait(timeout=10)
        return submit(client_request_id=key)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(send, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 202]
    rid, = {r.json()["request"]["id"] for r in responses}
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE client_request_id=:key"), dict(key=key)) == 1
        assert len(dispatches(conn, rid)) == len(ports.inquiry_messages(conn, ORG, UUID(rid))) == 1


def test_added_messages_during_claim_survive_switch(submit, seeded_db, db_client, monkeypatch):
    rid = UUID(submit().json()["request"]["id"])
    with seeded_db.begin() as conn:
        root, = dispatches(conn, rid)
        assert store.claim(conn, ORG, root["id"], datetime.now(KST) + timedelta(minutes=3))
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    for body in ("[TEST] 추가", "[TEST] 정정"):
        res = db_client.post(f"{URL}/{rid}/messages", headers=auth(seed.PARENT), json=dict(body=body))
        assert res.status_code == 201, res.text
    with seeded_db.connect() as conn:
        rows = dispatches(conn, rid)
        assert len(rows) == 3 and len({r["incident_id"] for r in rows}) == 1
        assert [r["input_version"] for r in rows] == [m["id"] for m in ports.messages(conn, ORG, rid)]
        scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(), child_id=seed.CHILD,
                      guardian_id=seed.PARENT)
        assert any(str(rid) in g["request_ids"] for g in ports.group_inquiries(conn, ORG, scope))
        assert not ports.group_inquiries(conn, ORG, replace(scope, guardian_id=seed.PARENT_OTHER))


@pytest.mark.parametrize("kind,extra", [("inquiry", "consultation"), ("consultation", "inquiry")])
def test_teacher_followup_once(submit, seeded_db, kind, extra):
    body = "[TEST] 식단은? 상담하고 싶어요"
    rid = UUID(submit(type=kind, body=body).json()["request"]["id"])
    with seeded_db.begin() as conn:
        root, = dispatches(conn, rid)
        claim = store.claim(conn, ORG, root["id"], datetime.now(KST) + timedelta(minutes=3))
        span = (body.index("상담"), len(body)) if extra == "consultation" else (0, body.index("?") + 1)
        item, = store.register_items(conn, ORG, claim, (WorkItem(2, extra, span),))
        for actor in (seed.PARENT, seed.TEACHER_OTHER):
            with pytest.raises(ApiError):
                commands.create_followup(conn, ORG, item, actor)
    def link(_):
        with seeded_db.begin() as conn:
            return commands.create_followup(conn, ORG, item, seed.TEACHER)

    with ThreadPoolExecutor(2) as pool:
        linked, = set(pool.map(link, range(2)))
    with seeded_db.begin() as conn:
        assert commands.create_followup(conn, ORG, item, seed.TEACHER) == linked
        assert store.get_dispatch(conn, ORG, item)["followup_request_id"] == linked
        req = ports.get_request(conn, ORG, linked)
        assert req["type"] == extra and req["previous_request_id"] is None and req["body"] == body[slice(*span)]
        assert req["requester_id"] == seed.PARENT and req["child_id"] == seed.CHILD
        assert conn.scalar(text("SELECT count(*) FROM requests WHERE client_request_id=:key"),
                           dict(key=req["client_request_id"])) == 1
        assert len(dispatches(conn, linked)) == len(ports.messages(conn, ORG, linked)) == 1


def test_care_history_and_stale_version(submit, seeded_db):
    rid = UUID(submit(type="medication").json()["request"]["id"])
    with seeded_db.begin() as conn:
        mid = commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 바뀐 시간")
        assert ports.care_messages(conn, ORG, rid)[-1]["id"] == mid == dispatches(conn, rid)[-1]["input_version"]
        scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(), child_id=seed.CHILD,
                      guardian_id=seed.PARENT)
        row = next(r for r in ports.care_requests(conn, ORG, scope, scope.today) if r["id"] == rid)
        assert row["care_history"][-1]["detail"]["version"] == 2
        with pytest.raises(ApiError) as error:
            commands.update_care(conn, ORG, rid, 1, {"care_detail": {}})
        assert error.value.code == "CARD_VERSION_CONFLICT"
        detail = row["care_detail"] | {"medication_time": "12시"}
        commands.update_care(conn, ORG, rid, 2, {"care_detail": detail})
        assert ports.get_request(conn, ORG, rid)["care_detail"] == detail
        result = ports.care(conn, ORG, scope, scope.today)
        assert any(r["request_id"] == str(rid) for r in result)
        assert all("care_history" not in r and "care_detail" not in r for r in result)


@pytest.mark.parametrize("notice", [True, False])
def test_parent_stream_ends_without_private_details(submit, seeded_db, db_client, monkeypatch, notice):
    rid = UUID(submit(body="[TEST] 내부 원문").json()["request"]["id"])
    with seeded_db.begin() as conn:
        root, = dispatches(conn, rid)
        if notice:
            until = datetime.now(KST) + timedelta(minutes=3)
            claim = store.claim(conn, ORG, root["id"], until)
        else:
            commands.save_classification(conn, ORG, rid, dict(intent="ask"))
            store.add_hold(conn, ORG, root["id"], Hold(HoldCode.ANSWER_GAP, "[TEST] 비공개 사유"))
    if notice:
        scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(), seed.TEACHER, seed.CHILD, seed.PARENT)
        event = Incident(ORG, root["incident_id"], "request", rid, root["input_version"], "inquiry", scope, root["trace_id"])
        owners = SimpleNamespace(transaction=db.transaction, requests=commands, store=store)
        model = SimpleNamespace(json=lambda *_: {"intent": "notice"})
        dispatch(event, owners, claim, lease_until=until, body="[TEST] 내부 원문", supervisor=model)
    with seeded_db.connect() as conn:
        assert len(ports.messages(conn, ORG, rid)) == 1
        assert not conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:id"), dict(id=rid))
    monkeypatch.setattr(streams, "MAX_SECONDS", 0)
    res = db_client.get(f"{URL}/{rid}/stream", headers=auth(seed.PARENT))
    assert res.status_code == 200 and "event: done" in res.text and "event: error" not in res.text
    assert "내부" not in res.text and "비공개" not in res.text and "hold_id" not in res.text
    assert ("awaiting_review" if notice else "classified") in res.text


def test_an_open_ask_goes_on_after_the_reply_and_a_new_message(submit, seeded_db):
    """답이 나간 뒤 새 글이 와도 열린 부탁은 그 글만 옮겨 이어 간다. 보호자가 거둔 부탁만 409다."""
    rid = UUID(submit().json()["request"]["id"])
    with seeded_db.begin() as conn:
        root, = dispatches(conn, rid)
        claim = store.claim(conn, ORG, root["id"], datetime.now(KST) + timedelta(minutes=3))
        first, item, gone = store.register_items(conn, ORG, claim, tuple(WorkItem(i, "consultation") for i in (2, 3, 4)))
        cards.save_review(conn, ORG, gone, CardDraft("consult_slots", "manual", {}))
        with pytest.raises(ApiError):
            commands.append_message(conn, ORG, rid, seed.TEACHER, "[TEST] 미승인")
        req = ports.get_request(conn, ORG, rid, lock=True)
        commands.set_status(conn, req, "approved", action="approved", actor_type="user", actor_id=seed.TEACHER)
        commands.append_message(conn, ORG, rid, seed.TEACHER, "[TEST] 승인 답")
        commands.set_status(conn, req, "sent_or_booked", action="sent", actor_type="user", actor_id=seed.TEACHER)
        linked = commands.create_followup(conn, ORG, first, seed.TEACHER)
        assert ports.get_request(conn, ORG, linked)["body"] == req["body"]
        commands.append_message(conn, ORG, rid, seed.PARENT, "[TEST] 다른 질문")
        dialogue = ports.messages(conn, ORG, rid)
        assert [r["input_version"] for r in dispatches(conn, rid) if r["seq"] is None] == [
            msg["id"] for msg in dialogue if msg["sender_role"] == "parent"]
        assert ports.get_request(conn, ORG, rid)["status"] == "received"
        later = commands.create_followup(conn, ORG, item, seed.TEACHER)
        assert later != linked and ports.get_request(conn, ORG, later)["body"] == req["body"]
        assert commands.create_followup(conn, ORG, item, seed.TEACHER) == later
        cards.close_ask(conn, ports.get_request(conn, ORG, rid, lock=True), gone, "withdrawn")
        with pytest.raises(ApiError) as closed:
            commands.create_followup(conn, ORG, gone, seed.TEACHER)
        assert closed.value.status == 409 and store.get_dispatch(conn, ORG, gone)["followup_request_id"] is None
        offset = len(dialogue[0]["body"]) + 1
        with pytest.raises(ApiError):
            commands.followup_body(dialogue, dict(evidence_start=offset, evidence_end=offset+3))


def test_create_command_and_typed_reads(submit, seeded_db):
    data = dict(client_request_id=str(uuid4()), type="consultation", body="[TEST] 상담", child_id=seed.CHILD)
    with seeded_db.begin() as conn:
        rid = commands.create_request(conn, ORG, seed.PARENT, data)
        assert commands.create_request(conn, ORG, seed.PARENT, data) == rid
        assert len(ports.consult_messages(conn, ORG, rid)) == len(dispatches(conn, rid)) == 1
        scope = Scope(ORG, seed.CLASS_STAR, seed.TEACHER, datetime.now(KST).date())
        assert rid in {r["id"] for r in ports.consult_requests(conn, ORG, scope)}
        assert rid not in {r["id"] for r in ports.inquiries(conn, ORG, scope)}
        with pytest.raises(LookupError):
            ports.inquiry_messages(conn, ORG, rid)
        with pytest.raises(PermissionError):
            ports.inquiries(conn, seed.NEIGHBORHOOD_ORG, scope)
