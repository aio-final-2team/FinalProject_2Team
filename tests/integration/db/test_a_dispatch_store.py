"""[TEST] 격리 DB에서 A 배정 저장·재전달·선점 경쟁과 항목별 복구를 검증한다."""

from db.seeds.pii import seed_event_query
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from inspect import getmembers, isfunction, signature
from threading import Barrier
from uuid import uuid4

import pytest
from db.seeds.pii import seed_text
from sqlalchemy import text

from app.mock import seed
from app.modules.orchestration import recovery, store
from app.modules.orchestration.interfaces import (
    CardDraft, Claim, DispatchStore, Hold, HoldCode, Incident, Report, RoleResult, Scope, WorkItem,
)
from db.seeds.consultations import seed_consultations

ORG, OTHER = seed.ORG, seed.NEIGHBORHOOD_ORG
QUESTION = WorkItem(1, "inquiry", (0, 3))
CONSULT = WorkItem(2, "consultation")
GAP = Hold(HoldCode.ANSWER_GAP, "010-1234-5678", (seed.CHILD, 42, "private@example.org"))


@pytest.fixture
def conn(seeded_db):
    with seeded_db.begin() as connection:
        yield connection


@pytest.fixture
def incident():
    scope = Scope(ORG, seed.CLASS_STAR, seed.PARENT, date.today(), seed.TEACHER, seed.CHILD, seed.PARENT)
    return Incident(ORG, uuid4(), "request", seed.REQUEST_COUGH, 1, "inquiry", scope, "[TEST]")


def deadline(conn):
    return conn.scalar(text("SELECT clock_timestamp() + interval '3 minutes'"))


def assign(conn, incident, *items):
    root = store.enqueue(conn, ORG, incident)
    claim = store.claim(conn, ORG, root, deadline(conn))
    return store.register_items(conn, ORG, claim, items)


def test_contract():
    for name, method in getmembers(DispatchStore, isfunction):
        if not name.startswith("_"):
            expected = signature(method)
            assert signature(getattr(store, name)) == expected.replace(parameters=list(expected.parameters.values())[1:])


def test_input_identity_and_design(conn, incident):
    sources = [("request", seed.REQUEST_COUGH), ("message", 77), ("daily_note", uuid4()),
               ("photo", uuid4()), ("booking", uuid4()), ("transcript", uuid4()), ("document", uuid4())]
    for kind, source in sources:
        event = replace(incident, incident_id=uuid4(), source_kind=kind, source_id=source)
        assert store.started_design(conn, kind, source) == "legacy"
        root = store.enqueue(conn, ORG, event)
        assert store.enqueue(conn, ORG, replace(event, incident_id=uuid4())) == root
        assert store.started_design(conn, kind, source) == "a"
        assert store.get_dispatch(conn, ORG, root)["incident_id"] == event.incident_id
        assert store.enqueue(conn, ORG, replace(event, input_version=2)) != root
        with pytest.raises(ValueError):
            store.enqueue(conn, ORG, replace(event, source_id=uuid4()))
        with pytest.raises(ValueError):
            store.enqueue(conn, ORG, replace(event, scope=replace(event.scope, child_id=None)))
    assert conn.scalar(text("SELECT count(*) FROM agent_dispatch")) == 2 * len(sources)


def test_document_per_class_and_same_work_twice(conn):
    scope = Scope(ORG, seed.CLASS_STAR, seed.DIRECTOR, date.today())
    event = Incident(ORG, uuid4(), "document", uuid4(), 1, None, scope, "[TEST]")
    other = replace(event, incident_id=uuid4(), scope=replace(scope, classroom_id=seed.CLASS_SUN))
    left, right = WorkItem(0, "event_check"), WorkItem(1, "event_check")
    first, second = assign(conn, event, left, right)
    third, = assign(conn, other, left)
    assert len({first, second, third}) == 3
    store.complete(conn, ORG, store.claim(conn, ORG, first, deadline(conn)), RoleResult(left))
    assert set(recovery.list_ready(conn, ORG)) == {second, third}
    assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id IS NULL AND detail ? 'dispatch_id'")) == 3


def test_concurrent_delivery_and_claim(seeded_db, incident):
    sync = Barrier(2, timeout=10)

    def deliver(_):
        with seeded_db.begin() as conn:
            sync.wait()
            return store.enqueue(conn, ORG, replace(incident, incident_id=uuid4()))

    def acquire(root):
        with seeded_db.begin() as conn:
            until = deadline(conn)
            sync.wait()
            claim = store.claim(conn, ORG, root, until)
            sync.wait()  # 승자가 커밋하기 전에 다른 연결도 대기 없이 반환해야 한다.
            return claim

    with ThreadPoolExecutor(max_workers=2) as pool:
        roots = list(pool.map(deliver, range(2)))
        assert roots[0] == roots[1]
        assert set(pool.map(acquire, roots)) == {None, Claim(roots[0], 1)}
    with seeded_db.begin() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch")) == 1
        assert store.claim(conn, ORG, roots[0], deadline(conn)) is None


def test_rollback_and_redelivery(seeded_db, incident):
    with seeded_db.begin() as conn:
        root = store.enqueue(conn, ORG, incident)
    with seeded_db.connect() as conn:
        assert recovery.list_ready(conn, ORG) == [root]
        store.register_items(conn, ORG, store.claim(conn, ORG, root, deadline(conn)), (QUESTION,))
        conn.rollback()
    with seeded_db.begin() as conn:
        assert recovery.list_ready(conn, ORG) == [root]
        assert store.get_dispatch(conn, ORG, root)["attempt"] == 0
        assert not conn.scalar(text("SELECT count(*) FROM events WHERE detail ? 'dispatch_id'"))
        item, = assign(conn, incident, QUESTION)
        assert recovery.list_ready(conn, ORG) == [item]


def test_expiry_fences_late_results_per_item(conn, incident):
    first, second = assign(conn, incident, QUESTION, CONSULT)
    until = deadline(conn)
    stale = store.claim(conn, ORG, first, until)
    active = store.claim(conn, ORG, second, until + timedelta(minutes=1))
    assert store.recover_expired(conn, OTHER, until) == []
    assert store.recover_expired(conn, ORG, until) == [first]
    assert store.recover_expired(conn, ORG, until) == []
    assert recovery.list_ready(conn, ORG) == [first]
    with pytest.raises(ValueError):
        store.complete(conn, ORG, stale, RoleResult(QUESTION))
    fresh = store.claim(conn, ORG, first, deadline(conn))
    assert fresh == Claim(first, stale.attempt + 1)
    with pytest.raises(ValueError):
        store.complete(conn, ORG, stale, RoleResult(QUESTION, holds=(GAP,)))
    with pytest.raises(ValueError):
        store.complete(conn, ORG, fresh, RoleResult(CONSULT))
    store.complete(conn, ORG, fresh, RoleResult(QUESTION))
    store.complete(conn, ORG, active, RoleResult(CONSULT))
    assert store.get_dispatch(conn, ORG, first)["status"] == "done"
    assert store.claim(conn, ORG, first, deadline(conn)) is None


def test_expired_before_sweep(conn, incident):
    root = store.enqueue(conn, ORG, incident)
    claim = store.claim(conn, ORG, root, deadline(conn))
    conn.execute(text("UPDATE agent_dispatch SET lease_until=clock_timestamp() WHERE id=:id"), {"id": root})
    with pytest.raises(ValueError):
        store.register_items(conn, ORG, claim, (QUESTION,))
    assert store.recover_expired(conn, ORG, deadline(conn)) == [root]


def test_open_items_by_version_and_handoff(conn, incident):
    second, first = assign(conn, incident, CONSULT, QUESTION)
    rows = store.list_items(conn, ORG, incident.incident_id, 1)
    assert [(r["id"], r["role"]) for r in rows] == [(first, "reply"), (second, "schedule")]
    assert (rows[0]["evidence_start"], rows[0]["evidence_end"]) == QUESTION.evidence_span
    other, = assign(conn, replace(incident, input_version=2), QUESTION)
    assert [r["id"] for r in store.list_items(conn, ORG, incident.incident_id, 2)] == [other]
    claim = store.claim(conn, ORG, first, deadline(conn))
    assert store.register_items(conn, ORG, claim, (CONSULT,)) == [second]
    with pytest.raises(ValueError):
        store.register_items(conn, ORG, claim, (replace(CONSULT, evidence_span=(1, 3)),))
    store.complete(conn, ORG, claim, RoleResult(QUESTION, reports=(Report("[TEST]"),)))
    assert store.get_dispatch(conn, ORG, first)["status"] == "escalated"
    assert [r["id"] for r in store.list_items(conn, ORG, incident.incident_id, 1)] == [second]


def test_holds_survive_card_and_release_once(conn, incident):
    item, = assign(conn, incident, QUESTION)
    gap = store.add_hold(conn, ORG, item, GAP)
    assert store.add_hold(conn, ORG, item, replace(GAP, reason="[TEST]")) == gap
    claim = store.claim(conn, ORG, item, deadline(conn))
    risk = Hold(HoldCode.RISK, "[TEST]")
    card = CardDraft("reply_draft", "[TEST]", {})
    store.complete(conn, ORG, claim, RoleResult(QUESTION, cards=(card,), holds=(risk,)))
    assert store.get_dispatch(conn, ORG, item)["status"] == "held"
    assert store.list_items(conn, ORG, incident.incident_id, 1) == []
    store.release_hold(conn, ORG, gap, seed.TEACHER)
    store.release_hold(conn, ORG, gap, seed.DIRECTOR)
    row = conn.execute(seed_text(conn, "SELECT * FROM agent_holds WHERE id=:id", reads=('agent_holds.reason', 'agent_holds.evidence')), {"id": gap}).mappings().one()
    assert row["reason"] == "[전화번호]" and row["evidence"] == [str(seed.CHILD), 42, "[이메일]"]
    assert row["released_by"] == seed.TEACHER and row["released_at"] is not None
    assert store.get_dispatch(conn, ORG, item)["status"] == "held"
    store.release_hold(conn, ORG, store.add_hold(conn, ORG, item, risk), seed.DIRECTOR)
    assert store.get_dispatch(conn, ORG, item)["status"] == "done"
    assert store.add_hold(conn, ORG, item, GAP) != gap
    assert store.get_dispatch(conn, ORG, item)["status"] == "held"
    events = conn.execute(seed_event_query(conn, """
        SELECT action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND detail->>'dispatch_id'=:item ORDER BY id
    """), dict(id=incident.source_id, item=str(item))).all()
    assert [e.action for e in events] == ["held", "held", "checked", "resumed", "resumed", "held"]
    assert all(e.detail["trace_id"] == "[TEST]" and "reason" not in e.detail for e in events)


def test_other_org_cannot_access(conn, incident):
    item, = assign(conn, incident, QUESTION)
    hold = store.add_hold(conn, ORG, item, GAP)
    with pytest.raises(PermissionError):
        store.enqueue(conn, OTHER, incident)
    assert store.claim(conn, OTHER, item, deadline(conn)) is None
    assert store.list_items(conn, OTHER, incident.incident_id, 1) == recovery.list_ready(conn, OTHER) == []
    with pytest.raises(LookupError):
        store.get_dispatch(conn, OTHER, item, lock=True)
    with pytest.raises(LookupError):
        store.add_hold(conn, OTHER, item, GAP)
    with pytest.raises(LookupError):
        store.release_hold(conn, OTHER, hold, seed.TEACHER)
    with pytest.raises(LookupError):
        store.link_followup(conn, OTHER, item, seed.REQUEST_PICKUP)


def test_followup_is_immutable(conn, incident):
    seed_consultations(conn)
    followup = seed.demo_id("7b1")  # 원 문의와 같은 아이·보호자의 상담 접수
    item, = assign(conn, incident, CONSULT)
    with pytest.raises(ValueError):
        store.link_followup(conn, ORG, item, incident.source_id)
    store.link_followup(conn, ORG, item, followup)
    store.link_followup(conn, ORG, item, followup)
    with pytest.raises(ValueError):
        store.link_followup(conn, ORG, item, seed.REQUEST_PICKUP)
    assert store.get_dispatch(conn, ORG, item)["followup_request_id"] == followup
    assert conn.scalar(text("SELECT count(*) FROM events WHERE detail ? 'followup_request_id'")) == 1
