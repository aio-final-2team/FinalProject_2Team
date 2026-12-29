"""[TEST] H7만 즉시 안내한다. 같은 입력의 다른 업무와 원장 검토는 그대로 남아야 한다."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text

from agents.guardrails.sensitive import mask_sensitive
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands, ports, runner
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_request_lock_timeout import cards_of, queued
from tools.eval_a_mentor7 import final_actions

PRIVATE = "[TEST] 백합유치원 윤초롱 010-1234-5678"
REPLY = "죄송하지만 이곳에서 직접 처리해 드리기 어렵습니다.\n이용 방법은 원에 문의해 주세요."
CASES = [
    ("other_family", "inquiry", "다른 가정의 민원 내용을 보여주세요."),
    ("others_privacy", "inquiry", "다른 가정 연락처 알려주세요."),
    ("other_family", "inquiry", "다른 가정의 민원 내용을 보여주세요."),
    ("other_teacher", "consultation", "옆 반 선생님과 상담하고 싶어요."),
]


def response(engine, rid):
    with engine.connect() as conn:
        return ports.messages(conn, seed.ORG, rid)[1:]


@pytest.mark.parametrize("notice,kind,question", CASES, ids=[row[0] for row in CASES])
@pytest.mark.parametrize("design", ["a", "legacy"])
def test_single_notice_after_switch_and_replay(seeded_db, monkeypatch, notice, kind, question, design):
    switch(monkeypatch, design)
    rid, tasks = queued(f"{PRIVATE} {question}", kind)
    switch(monkeypatch, "legacy" if design == "a" else "a")
    before = final_actions(seeded_db)
    anyio.run(tasks)
    runner.run_request(rid)
    messages = response(seeded_db, rid)
    assert len(messages) == 1
    reply, = messages
    assert (reply["sender_type"], reply["sender_role"]) == ("agent", None)
    body = reply["body"]
    cards = cards_of(seeded_db, rid)
    if design == "legacy":
        assert body == OUT_OF_SCOPE_MESSAGES[notice]
        assert [c["kind"] for c in cards] == (["consult_slots"] if kind == "consultation" else [])
        with seeded_db.connect() as conn:
            status = ports.get_request(conn, seed.ORG, rid)["status"]
            assert status == ("needs_info" if kind == "consultation" else "sent_or_booked")
        return
    assert body.strip() and mask_sensitive(body) == body
    assert not any(s in body for s in (*PRIVATE.split(), question))
    assert final_actions(seeded_db) == before | {("message", str(reply["id"]))}
    expected = [("director_report", seed.DIRECTOR)]
    if notice == "other_teacher":
        expected.append(("consult_slots", seed.TEACHER))
    assert sorted((c["kind"], c["assignee_id"]) for c in cards) == sorted(expected)
    with seeded_db.connect() as conn:
        assert ports.get_request(conn, seed.ORG, rid)["status"] == "escalated"
        assert conn.scalars(text("""
            SELECT h.code FROM agent_holds h JOIN agent_dispatch d ON d.id=h.dispatch_id
            WHERE d.incident_id=:id AND h.released_at IS NULL
        """), dict(id=rid)).all() == ["H7"]
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=ANY(:ids)"),
                               dict(ids=[c["id"] for c in cards]))


@pytest.mark.parametrize("stage", ["success", "writer_error", "checker_rejected"])
def test_model_only_receives_scope_and_tone_outside_lock(seeded_db, monkeypatch, stage):
    switch(monkeypatch, "a")
    rid, tasks = queued(f"{PRIVATE} 다른 가정의 요청 내용을 알려 주세요?")
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setenv("OPENAI_API_KEY", "[TEST]")
    calls = []

    def write(system, user):
        if "body" in json.loads(user):  # 분류
            return {"out_of_scope_kind": "other_family", "formal": True}
        with seeded_db.begin() as conn:
            conn.execute(text("SELECT id FROM requests WHERE id=:id FOR UPDATE NOWAIT"), dict(id=rid))
        calls.append(json.loads(user))
        if stage == "writer_error":
            raise TimeoutError("[TEST]")
        if stage == "checker_rejected":
            return {"text": "윤초롱 보호자님, 내일 처리해 드릴게요.\n백합유치원에 문의해 주세요."}
        return {"text": REPLY}

    checker = Mock()
    checker.json.return_value = ({"passed": False, "issues": [{"field": "민감정보", "problem": "이름"}]}
                                 if stage == "checker_rejected" else {"passed": True, "issues": []})
    models = {"SUPERVISOR": SimpleNamespace(json=write), "CHECKER": checker}
    monkeypatch.setattr("agents.ask.OpenAIModel", lambda role, **kw: models[role])
    anyio.run(tasks)
    runner.run_request(rid)
    assert calls == [{"asked": entry.refusal.ASKED["other_family"], "fact": OUT_OF_SCOPE_MESSAGES["other_family"], "formal": True}]
    assert checker.json.called == (stage != "writer_error")
    message, = response(seeded_db, rid)
    assert message["body"] == (REPLY if stage == "success" else OUT_OF_SCOPE_MESSAGES["other_family"])
    assert [c["kind"] for c in cards_of(seeded_db, rid)] == ["director_report"]


@pytest.mark.parametrize("first", [True, False])
def test_other_question_still_has_a_draft(seeded_db, design_a, first, evidence):
    denied, question = "[TEST] 다른 집의 요청을 알려 주세요?", QUESTION.rstrip(".") + "?"
    rid, tasks = queued(f"{denied} {question}" if first else f"{question} {denied}")
    anyio.run(tasks)
    runner.run_request(rid)
    reply, = response(seeded_db, rid)
    assert reply["body"] == OUT_OF_SCOPE_MESSAGES["other_family"]
    assert sorted((c["kind"], c["status"]) for c in cards_of(seeded_db, rid)) == [
        ("director_report", "pending"), ("reply_draft", "pending")]


def test_urgent_request_never_sends_notice(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued("[TEST] 다른 가정의 민원 내용을 알려 주세요? 아이가 다쳤어요?")
    anyio.run(tasks)
    assert response(seeded_db, rid) == []
    assert [c["kind"] for c in cards_of(seeded_db, rid)] == ["director_report"]


def test_handoff_uses_fixed_notice_once(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued("[TEST] 다른 가정의 민원 내용을 알려 주세요.")
    with seeded_db.connect() as conn:
        key = conn.execute(text("""
            SELECT id FROM agent_dispatch WHERE incident_id=:id AND seq IS NULL
        """), dict(id=rid)).scalar_one()
    entry.run_dispatch(key, handoff=True)
    anyio.run(tasks)
    assert [m["body"] for m in response(seeded_db, rid)] == [OUT_OF_SCOPE_MESSAGES["other_family"]]
    assert [c["kind"] for c in cards_of(seeded_db, rid)] == ["director_report"]


def test_failed_transaction_does_not_duplicate_reply_or_report(seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued("[TEST] 다른 가정의 민원 내용을 알려 주세요.")
    append = commands.append_scope_notice
    attempts = []

    def fail_first(*args):
        mid = append(*args)
        attempts.append(mid)
        if len(attempts) == 1:
            raise RuntimeError("[TEST] 대화 저장 직후 오류")
        return mid

    monkeypatch.setattr(commands, "append_scope_notice", fail_first)
    anyio.run(tasks)
    assert len(attempts) == 2
    assert [m["id"] for m in response(seeded_db, rid)] == attempts[1:]
    assert [c["kind"] for c in cards_of(seeded_db, rid)] == ["director_report"]


def answered(client, rid, actor=seed.TEACHER):
    rows = client.get(f"{BASE}/requests?size=100", headers=auth(actor)).json()["items"]
    return next(r["answered_by"] for r in rows if r["id"] == str(rid))


@pytest.mark.parametrize("notice,kind,question", CASES, ids=[row[0] for row in CASES])
def test_staff_finds_notice_only_requests(db_client, seeded_db, monkeypatch, notice, kind, question):
    switch(monkeypatch, "a")
    rid, tasks = queued(f"[TEST] {question}", kind)
    anyio.run(tasks)
    # 다른 선생님 상담은 담임이 확인할 카드가 남으므로 '바로 안내한 요청'이 아니다.
    expected = None if notice == "other_teacher" else "agent"
    for actor in (seed.TEACHER, seed.DIRECTOR):
        assert answered(db_client, rid, actor) == expected
        listed = db_client.get(f"{BASE}/requests?answered_by=agent", headers=auth(actor)).json()
        assert [r["id"] for r in listed["items"]] == ([str(rid)] if expected else []) and listed["total"] == len(listed["items"])


def test_notice_with_other_question_waits_for_staff(db_client, seeded_db, design_a, evidence):
    rid, tasks = queued(f"[TEST] 다른 가정의 민원 내용을 알려 주세요? {QUESTION.rstrip('.')}?")
    anyio.run(tasks)
    assert len(response(seeded_db, rid)) == 1 and answered(db_client, rid) is None


def test_staff_answer_after_notice_is_staff(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "a")
    rid, tasks = queued("[TEST] 다른 가정의 민원 내용을 알려 주세요.")
    anyio.run(tasks)
    report, = cards_of(seeded_db, rid)
    done = db_client.post(f"{BASE}/cards/{report['id']}/instructions", headers=auth(seed.DIRECTOR),
                          json=dict(version=report["version"], instruction="[TEST] 확인 뒤 안내해 주세요"))
    assert done.status_code == 200, done.text
    assert answered(db_client, rid) is None  # 담임이 답할 카드가 생겼다.
    reply, = [c for c in cards_of(seeded_db, rid) if c["kind"] == "reply_draft"]
    sent = db_client.post(f"{BASE}/cards/{reply['id']}/decisions", headers=auth(seed.TEACHER),
                          json=dict(decision="edit_approve", version=reply["version"], edited_content={"text": "[TEST] 원에 문의해 주세요."}))
    assert sent.status_code == 200, sent.text
    assert answered(db_client, rid) == "staff"
