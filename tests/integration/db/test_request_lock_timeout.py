"""요청 처리의 모델 호출이 요청 행 잠금 밖에서 돌고, 3분을 넘기면 초안 없는 카드로 넘기는지 실제 DB에서 확인한다."""

import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.mock import seed
from app.core import users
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
            "events": connection.execute(text("SELECT id,action,detail FROM events WHERE request_id=:id ORDER BY id"),
                                         {"id": request_id}).all(),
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


def test_ai_timeout_hands_off_empty_card_then_fills_untouched_card_with_late_draft(db_client, seeded_db, monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()

    def hold(role):
        if role == "DOCUMENT":
            entered.set()
            release.wait(10)

    use_model(seeded_db, monkeypatch, hold)
    original = agent_stub.run_request

    def tracked(request_id):
        try:
            return original(request_id)
        finally:
            finished.set()

    monkeypatch.setattr(agent_stub, "run_request", tracked)
    monkeypatch.setattr(runner, "AI_TIMEOUT_SECONDS", 0.3)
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
