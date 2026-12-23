"""요청 처리의 모델 호출이 요청 행 잠금 밖에서 돌고, 3분을 넘기면 초안 없는 카드로 넘기는지 실제 DB에서 확인한다."""

import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from dataclasses import replace
from datetime import datetime, timedelta

import anyio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.mock import seed
from app.core import config, jobs, users
from app.core.schedule import KST
from app.core.auth import issue_token
from app.modules.requests import agent_stub, runner
from db.seeds.documents import seed_documents

BODY = "[TEST] 겨울방학 언제부터인가요?"


class SlowModel:
    """자료·검사 AI 대역. 부를 때마다 hook을 먼저 부른다."""
    hook = None
    chunk_id = None

    def __init__(self, role):
        self.role = role

    def json(self, system, user):
        SlowModel.hook(self.role)
        if self.role == "CHECKER":
            return {"passed": True, "issues": []}
        return {"text": "[TEST] 자료 확인 답", "evidence": [{"chunk_id": SlowModel.chunk_id, "quote": "12월 24일"}],
                "no_evidence": False, "conflict": False}


def use_model(seeded_db, monkeypatch, hook):
    with seeded_db.begin() as connection:
        seed_documents(connection)
        SlowModel.chunk_id = connection.scalar(text("""
            SELECT ch.id FROM document_chunks ch JOIN documents d ON d.id=ch.document_id
            WHERE d.title='겨울방학 안내' AND ch.location='1쪽 겨울방학 기간'
        """))
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    monkeypatch.setenv("ANSWER_GATHER", "fixed")  # 고정 검색과 자료·검사 두 모델 순서를 보는 시험이에요(자료 찾는 AI는 tests/unit/test_gather.py)
    from agents.graphs import answer as graph
    SlowModel.hook = staticmethod(hook)
    monkeypatch.setattr(graph, "OpenAIModel", SlowModel)


def submit(db_client, trace_id=None):
    login = db_client.post("/api/v1/auth/login", json={"login_id": "parent01", "password": "demo1234"})
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    if trace_id:
        headers["X-Request-ID"] = trace_id
    response = db_client.post("/api/v1/requests", headers=headers,
                              json={"client_request_id": str(uuid4()), "type": "inquiry", "body": BODY,
                                    "child_id": str(seed.CHILD)})
    assert response.status_code == 202, response.text
    return response.json()["request"]["id"]


def cards_of(seeded_db, request_id):
    with seeded_db.connect() as connection:
        return connection.execute(text("SELECT * FROM cards WHERE request_id=:id ORDER BY created_at,id"),
                                  {"id": request_id}).mappings().all()


def handoff_reasons(seeded_db, request_id):
    with seeded_db.connect() as connection:
        return connection.scalars(text("""
            SELECT detail->>'handoff_reason' FROM events WHERE request_id=:id AND detail ? 'handoff_reason' ORDER BY id
        """), {"id": request_id}).all()


def request_snapshot(seeded_db, request_id):
    with seeded_db.connect() as connection:
        return {
            "cards": connection.execute(text("SELECT id,status,version,draft,check_result FROM cards WHERE request_id=:id ORDER BY id"),
                                        {"id": request_id}).mappings().all(),
            "status": connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": request_id}),
            "evidence": connection.execute(text("""
                SELECT card_id,chunk_id,quote FROM card_evidence
                WHERE card_id IN (SELECT id FROM cards WHERE request_id=:id) ORDER BY card_id,chunk_id
            """), {"id": request_id}).all(),
            "events": connection.execute(text("""
                SELECT id,action,detail FROM events WHERE request_id=:id AND detail->>'record_only' IS NULL ORDER BY id
            """), {"id": request_id}).all(),
            "notifications": connection.execute(text("""
                SELECT id,kind FROM notifications WHERE request_id=:id ORDER BY id
            """), {"id": request_id}).all(),
        }


def test_answer_models_run_outside_request_row_lock(db_client, seeded_db, monkeypatch):
    from app.core.db import get_engine

    seen = []

    def probe(role):
        checked_out = get_engine().pool.checkedout()  # 아래 탐침 연결보다 먼저 잰다
        with seeded_db.connect() as connection:
            try:
                connection.execute(text("SELECT id FROM requests WHERE body=:body FOR UPDATE NOWAIT"), {"body": BODY})
                lockable = True
            except OperationalError:  # 예전에는 모델 호출 동안 실행이 이 행을 잠가 두었다
                lockable = False
        seen.append((role, checked_out, lockable))

    use_model(seeded_db, monkeypatch, probe)
    request_id = submit(db_client, trace_id="[TEST]-y065-trace")
    assert seen == [("DOCUMENT", 0, True), ("CHECKER", 0, True)]
    [card] = cards_of(seeded_db, request_id)
    assert card["draft"]["text"] == "[TEST] 자료 확인 답" and card["check_result"]["passed"] is True
    with seeded_db.connect() as connection:  # 실행기 스레드에서 쓴 이력도 접수 요청과 같은 trace_id(API 1.3)
        traces = connection.execute(text("""
            SELECT action, detail->>'trace_id' FROM events WHERE request_id=:id AND actor_type='agent' ORDER BY id
        """), {"id": request_id}).all()
    assert {action for action, _ in traces} >= {"classified", "assigned", "drafted"}
    assert {trace for _, trace in traces} == {"[TEST]-y065-trace"}


def blocked_model(seeded_db, monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()

    def hold(role):
        if role == "DOCUMENT":
            entered.set()
            assert release.wait(10)

    use_model(seeded_db, monkeypatch, hold)
    original = agent_stub.run_request

    def tracked(request_id):
        try:
            return original(request_id)
        finally:
            finished.set()

    monkeypatch.setattr(agent_stub, "run_request", tracked)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0.3)
    return entered, release, finished


def test_ai_timeout_hands_off_empty_card_then_fills_untouched_card_with_late_draft(db_client, seeded_db, monkeypatch):
    entered, release, finished = blocked_model(seeded_db, monkeypatch)
    request_id = submit(db_client)  # 실행기는 0.3초 뒤 기다리기를 멈추고 넘긴다. 모델은 아직 도는 중
    assert entered.wait(5)  # 늦은 실행은 첫 확인을 지나 모델까지 갔다. 버려지는 곳은 저장 직전 재확인이다
    [card] = cards_of(seeded_db, request_id)
    assert card["kind"] == "reply_draft" and card["assignee_id"] == seed.TEACHER and card["status"] == "pending"
    # 빈 카드에도 왜 비었는지는 적혀 있어요
    assert not card["draft"].get("text") and card["check_result"] == {
        "passed": False, "issues": [{"field": "출처", "problem": "AI가 3분 안에 초안을 끝내지 못했어요."}], "attempt": 0}
    assert handoff_reasons(seeded_db, request_id) == ["ai_timeout"]

    release.set()
    assert finished.wait(10)  # 아무도 손대지 않은 빈 카드라, 늦게 온 초안을 버리지 않고 채운다
    [late] = cards_of(seeded_db, request_id)
    assert late["id"] == card["id"] and late["draft"]["text"] == "[TEST] 자료 확인 답"
    assert late["check_result"]["passed"] is True and late["version"] == card["version"] + 1
    with seeded_db.connect() as connection:
        assert connection.scalar(text("SELECT status FROM requests WHERE id=:id"), {"id": request_id}) == "awaiting_review"
        assert connection.scalar(text("SELECT count(*) FROM card_evidence WHERE card_id=:id"), {"id": card["id"]}) == 1
        assert connection.scalar(text("""
            SELECT count(*) FROM events WHERE request_id=:id AND action='drafted' AND detail->>'late'='true'
        """), {"id": request_id}) == 1


@pytest.mark.parametrize("decision", ["edit_approve", "reject"])
def test_late_draft_keeps_teacher_decision(db_client, seeded_db, monkeypatch, decision):
    entered, release, finished = blocked_model(seeded_db, monkeypatch)
    try:
        request_id = submit(db_client)
        assert entered.wait(5)
        [card] = cards_of(seeded_db, request_id)
        assert handoff_reasons(seeded_db, request_id) == ["ai_timeout"]
        assert not card["draft"].get("text")
        assert card["assignee_id"] == seed.TEACHER and card["status"] == "pending"
        teacher = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}
        body = {"version": card["version"], "decision": decision}
        if decision == "edit_approve":
            body["edited_content"] = {"text": "[TEST] 담임이 직접 확인했어요."}
        else:
            body["reason_code"] = "wrong_fact"
        response = db_client.post(f"/api/v1/cards/{card['id']}/decisions", headers=teacher, json=body)
        assert response.status_code == 200, response.text
        before = request_snapshot(seeded_db, request_id)
        assert before["status"] == ("sent_or_booked" if decision == "edit_approve" else "awaiting_review")
        assert len(before["cards"]) == (1 if decision == "edit_approve" else 2)
    finally:
        release.set()
    assert finished.wait(10)
    assert request_snapshot(seeded_db, request_id) == before


def test_teacher_can_read_while_model_waits(db_client, seeded_db, monkeypatch):
    entered, release, finished = blocked_model(seeded_db, monkeypatch)
    request_id = submit(db_client)
    assert entered.wait(5)
    [card] = cards_of(seeded_db, request_id)
    teacher = {"Authorization": "Bearer " + issue_token(users.get_user(seed.TEACHER))}

    def read_and_lock():
        detail = db_client.get(f"/api/v1/cards/{card['id']}", headers=teacher)
        listing = db_client.get("/api/v1/cards", headers=teacher)
        with seeded_db.begin() as connection:
            locked = connection.scalar(text("SELECT id FROM requests WHERE id=:id FOR UPDATE NOWAIT"),
                                       {"id": request_id})
        return detail, listing, locked

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            detail, listing, locked = pool.submit(read_and_lock).result(timeout=1)
        assert detail.status_code == 200, detail.text
        assert listing.status_code == 200, listing.text
        assert str(locked) == request_id
    finally:
        release.set()
    assert finished.wait(10)


def test_timeout_error_raised_by_agent_is_ai_failed(db_client, seeded_db, monkeypatch):
    def broken(request_id):
        raise TimeoutError("[TEST] 도구 시간 초과")

    monkeypatch.setattr(agent_stub, "run_request", broken)
    request_id = submit(db_client)
    assert handoff_reasons(seeded_db, request_id) == ["ai_failed", "ai_failed"]  # tool_failed 이력 + 인계
    assert len(cards_of(seeded_db, request_id)) == 1


@pytest.fixture
def a_owners(monkeypatch):
    from types import SimpleNamespace
    from app.modules import consultations, daily_notes, documents
    # 담당 모듈을 대역으로 바꾸기 전에 먼저 불러야 모듈 맨 위의 참조가 진짜 함수를 잡아요.
    from app.modules.orchestration import staff_instructions  # noqa: F401
    from app.modules.orchestration.interfaces import CardDraft, RoleResult

    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    calls = []

    def answer(event, item, sources):
        calls.append(item.seq)
        return RoleResult(item, (CardDraft("reply_draft", "inquiry", {"text": f"[TEST] 답 {item.seq}"}),))

    for module, name in ((daily_notes, "review"), (consultations, "event_checks"),
                         (consultations, "preparation"), (documents, "reply_service")):
        monkeypatch.setattr(module, name, SimpleNamespace(), raising=False)
    documents.reply_service.draft_answer = answer
    return calls


def queued(body=BODY, kind="inquiry"):
    from fastapi import BackgroundTasks
    from app.backend import RequestActions

    tasks = BackgroundTasks()
    req, _ = RequestActions().create(users.get_user(seed.PARENT), background_tasks=tasks, client_request_id=str(uuid4()),
                                    type=kind, body=body, child_id=seed.CHILD, previous_request_id=None,
                                    trace_id="[TEST] A")
    return req["id"], tasks


@pytest.mark.parametrize("mode", ["api", "worker"])
def test_a_api_and_worker_use_saved_path_once(seeded_db, a_owners, monkeypatch, mode):
    from app import worker
    from app.modules.requests import graph_agent

    for module in (jobs, worker):
        monkeypatch.setattr(module, "settings", replace(module.settings, run_in=mode, data_backend="db"))
    monkeypatch.setitem(worker.celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(worker.celery_app.conf, "broker_url", "memory://")
    rid, tasks = queued("[TEST] 식단? 준비물?")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    anyio.run(tasks)
    assert a_owners == [1, 2]
    runner.run_request(rid)
    agent_stub.run_request(rid)
    assert graph_agent.run_request(rid) is None
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "awaiting_review"
        refs = conn.scalars(text("SELECT card_id FROM agent_reviews WHERE incident_id=:id"), dict(id=rid)).all()
        assert len(refs) == 2 and set(refs) == {c["id"] for c in cards_of(seeded_db, rid)}
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 1
    assert a_owners == [1, 2]


@pytest.mark.parametrize("design", ["legacy", "a"])
def test_scope_notice_uses_original_design(seeded_db, a_owners, monkeypatch, design):
    # legacy는 고정 안내 후 바로 끝내고, A는 안내와 함께 원장에게 넘긴다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    rid, tasks = queued("[TEST] 원비 결제해 주세요.")
    anyio.run(tasks)
    assert not a_owners
    legacy = design == "legacy"
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 2
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == (
            "sent_or_booked" if legacy else "escalated")
        assert conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action='out_of_scope_answered'"),
                           dict(id=rid)) == (1 if legacy else 0)
        assert not conn.scalar(text("SELECT count(*) FROM events WHERE request_id=:id AND action IN ('sent','approved')"),
                               dict(id=rid))


@pytest.mark.parametrize("slow_seq", [1, 2])
def test_a_timeout_hands_off_only_once(seeded_db, a_owners, monkeypatch, slow_seq):
    from app.modules.documents import reply_service

    entered, release = threading.Event(), threading.Event()
    original = reply_service.draft_answer

    def slow(*args):
        if args[1].seq != slow_seq:
            return original(*args)
        entered.set()
        release.wait(15)
        return original(*args)

    monkeypatch.setattr(reply_service, "draft_answer", slow)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 1)
    rid, _ = queued("[TEST] 식단? 준비물?")
    try:
        runner.run_request(rid)
        assert entered.is_set()
        assert {c["draft"].get("text") for c in cards_of(seeded_db, rid)} == {f"[TEST] 답 {3 - slow_seq}", None}
        assert handoff_reasons(seeded_db, rid) == ["ai_timeout"]
    finally:
        release.set()
    runner.run_request(rid)
    assert len(cards_of(seeded_db, rid)) == 2


def test_a_recover_only_expired_item_or_handoff_after_second_interval(seeded_db, a_owners, monkeypatch):
    from app.modules.orchestration import entry, store
    from app.modules.orchestration.interfaces import RoleResult, WorkItem

    rid, _ = queued("[TEST] 식단? 준비물? 방학?")
    now = datetime.now(KST)
    with seeded_db.begin() as conn:
        key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id"), dict(id=rid))
        claim = store.claim(conn, seed.ORG, key, now + entry.INTERVAL)
        items = tuple(WorkItem(i, "inquiry") for i in (1, 2, 3))
        keys = store.register_items(conn, seed.ORG, claim, items)
        claims = [store.claim(conn, seed.ORG, k, now + entry.INTERVAL) for k in keys]
        store.complete(conn, seed.ORG, claims[0], RoleResult(items[0]))
    published = []
    monkeypatch.setattr(jobs, "publish", lambda job, key: published.append(key))
    assert not entry.sweep(now + timedelta(minutes=4), "worker")
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: entry.sweep(now + entry.INTERVAL, "worker"), range(2)))
    assert len(published) == 2 and set(published) == set(keys[1:])
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(entry.run_dispatch, [keys[1]] * 2))
    assert a_owners == [2]
    assert entry.sweep(now + 2 * entry.INTERVAL, "worker") == 1
    assert not entry.sweep(now + 3 * entry.INTERVAL, "worker")
    assert handoff_reasons(seeded_db, rid) == ["card_missing"]
    assert len(cards_of(seeded_db, rid)) == 2 and a_owners == [2]


def test_a_retry_exhaustion_hands_off_once_with_parallel_sweeps(seeded_db, a_owners, monkeypatch):
    from app.modules.orchestration import entry, store

    executions = []
    original_execute = entry._Run.execute

    def counted(self, row):
        executions.append(self.root.dispatch_id)
        return original_execute(self, row)

    monkeypatch.setattr(entry._Run, "execute", counted)

    rid, _ = queued()
    for _ in range(3):
        with seeded_db.begin() as conn:
            key = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL"),
                              {"id": rid})
            assert store.claim(conn, seed.ORG, key, datetime.now(KST) + entry.INTERVAL)
            until = store.get_dispatch(conn, seed.ORG, key)["lease_until"]
            store.recover_expired(conn, seed.ORG, until)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: entry.sweep(datetime.now(KST), "api"), range(2)))
    # 겹친 순회에서 잠긴 항목을 건너뛸 수 있어 한 번 더 회수한다.
    entry.sweep(datetime.now(KST) + entry.INTERVAL + timedelta(seconds=1), "api")
    assert handoff_reasons(seeded_db, rid) == ["card_missing"]
    assert executions == []
    assert len(cards_of(seeded_db, rid)) == 1
    assert entry.sweep(datetime.now(KST), "api") == 0
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM agent_dispatch WHERE id=:id"), {"id": key}) != "open"
        assert conn.scalar(text("""
            SELECT count(*) FROM events WHERE detail->>'dispatch_id'=:id
              AND detail->>'retry_exhausted'='true'
        """), {"id": str(key)}) == 1
    with seeded_db.begin() as conn:
        assert store.reopen_dispatch(conn, seed.ORG, key)
    assert entry.sweep(datetime.now(KST), "api") == 1
    assert executions == [key]


def test_a_consultation_saves_slots_before_booking(seeded_db, a_owners):
    rid, tasks = queued("[TEST] 상담 희망", "consultation")
    anyio.run(tasks)
    [card] = cards_of(seeded_db, rid)
    assert card["kind"] == "consult_slots" and "slots" not in card["draft"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM consultation_slots WHERE card_id=:id"), dict(id=card["id"])) == 3
        assert conn.scalar(text("SELECT count(*) FROM consultation_bookings WHERE request_id=:id"), dict(id=rid)) == 0
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "needs_info"


def test_a_event_conflict_registers_correction_once(seeded_db, a_owners):
    from app.modules.consultations import event_checks
    from app.modules.orchestration import entry
    from tests.integration.db.test_a_sources import EVENT, upload

    doc, _ = upload(f"- {EVENT}: 2026-12-23(금)")
    event_checks.event_inputs = lambda conn, event, claim, key: dict(event_key=key, facts=[], conflicts=[{"id": 1}])
    event_checks.event_check = lambda *args: uuid4()
    event_checks.schedule_read = lambda conn, org, event, key: dict(facts=[], conflicts=[{"id": 1}])
    for _ in range(2):
        assert entry.run_source("event_check", doc["id"])
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM agent_holds WHERE code='H1'")) == 1
    assert a_owners == [2]


def test_event_inputs_exception_hands_off_after_second_sweep(seeded_db, a_owners, monkeypatch):
    from app.modules.documents import ingest
    from app.modules.orchestration import entry
    from tests.integration.db.test_a_sources import EVENT, upload

    doc, _ = upload(f"- {EVENT}: 2026-12-23(금)")

    def broken(*args):
        raise RuntimeError("injected event inputs failure")

    monkeypatch.setattr(ingest, "event_check_calendar", broken)
    with pytest.raises(RuntimeError, match="injected event inputs failure"):
        entry.run_source("event_check", doc["id"])
    now = datetime.now(KST)
    entry.sweep(now, "api")
    entry.sweep(now + entry.INTERVAL + timedelta(seconds=1), "api")
    with seeded_db.connect() as conn:
        assert conn.scalar(text("""
            SELECT count(*) FROM agent_dispatch WHERE source_kind='event_check' AND source_id=:id
              AND seq IS NOT NULL AND status='open'
        """), {"id": str(doc["id"])}) == 0


def test_a_new_message_uses_original_design_after_rollback(db_client, seeded_db, a_owners, monkeypatch):
    from app import backend

    monkeypatch.setattr(backend, "request_actions", backend.RequestActions())
    rid = submit(db_client)
    assert a_owners == [1]
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    headers = {"Authorization": "Bearer " + issue_token(users.get_user(seed.PARENT))}
    response = db_client.post(f"/api/v1/requests/{rid}/messages", headers=headers, json={"body": "[TEST] 다쳤어요"})
    assert response.status_code == 201 and a_owners == [1]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=rid)) == "escalated"
        assert conn.scalar(text("SELECT count(*) FROM request_messages WHERE request_id=:id"), dict(id=rid)) == 2
        assert conn.scalar(text("SELECT count(*) FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL"), dict(id=rid)) == 2
