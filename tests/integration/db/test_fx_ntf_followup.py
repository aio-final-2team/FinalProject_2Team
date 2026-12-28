"""[TEST] 추가 글 알림은 새 카드의 수신자와 보고가 생긴 이유를 따른다."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from agents.graphs import dispatch
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.requests import agent_stub, commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_reply import run, start
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_r4fix_b import post, reported as reported
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def set_active(engine, user, active):
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=:active WHERE id=:id"), dict(id=user, active=active))


@pytest.mark.parametrize("body", ["식단? 다른 가정의 민원 내용을 알려 주세요?", "다른 가정의 민원 내용을 알려 주세요? 식단?"],
                         ids=["reply_first", "report_first"])
def test_director_can_instruct_from_notice(db_client, seeded_db, reported, body):
    set_active(seeded_db, seed.TEACHER, False)
    post(db_client, reported, body)
    active = [c for c in cards_of(seeded_db, reported) if c["status"] != "rejected"]
    assert sorted((c["kind"], c["status"]) for c in active) == [
        ("director_report", "pending"), ("reply_draft", "unassigned"), ("reply_draft", "unassigned")]  # 보고했던 첫 질문도 남아요
    (recipient, cid), = parent_notices(seeded_db, reported)
    assert recipient == seed.DIRECTOR
    linked = next(c for c in active if c["id"] == cid)
    response = db_client.post(f"{BASE}/cards/{cid}/instructions", headers=auth(recipient),
                              json=dict(version=linked["version"], instruction="[TEST] 확인해 주세요."))
    assert response.status_code == 200, (linked["kind"], response.text)
    assert linked["kind"] == "director_report"


def test_unassigned_reply_survives_last_item_without_card(seeded_db, reported):
    set_active(seeded_db, seed.TEACHER, False)
    with seeded_db.begin() as conn:
        commands.append_message(conn, seed.ORG, reported, seed.PARENT, "식단? 확인했습니다.")
    items = [dict(work_type="inquiry", quote="식단?", intent="ask"),
             dict(work_type="inquiry", quote="확인했습니다.", intent="notice")]
    carried, first, last = run(seeded_db, reported, SimpleNamespace(json=lambda *_: dict(items=items)))
    assert carried.cards and first.cards and not last.cards
    replies = [c["id"] for c in cards_of(seeded_db, reported) if c["status"] == "unassigned"]
    (recipient, cid), = parent_notices(seeded_db, reported)
    assert len(replies) == 2 and recipient == seed.DIRECTOR and cid in replies


def test_manual_report_retry_does_not_replay_message(db_client, seeded_db, reported):
    post(db_client, reported, QUESTION)
    replies = [c["id"] for c in cards_of(seeded_db, reported) if c["status"] == "pending"]
    (recipient, cid), = parent_notices(seeded_db, reported)
    assert len(replies) == 2 and recipient == seed.TEACHER and cid in replies
    changed = db_client.post(f"{BASE}/cards/{cid}/reassign", headers=auth(seed.DIRECTOR),
                             json=dict(assignee_id=str(seed.TEACHER_OTHER), reason="[TEST] 인계"))
    assert changed.status_code == 200, changed.text
    set_active(seeded_db, seed.DIRECTOR, False)
    raised = decide(db_client, cid, "escalate", version=changed.json()["card"]["version"], actor=seed.TEACHER_OTHER)
    assert raised.status_code == 200 and raised.json()["next_card_id"] is None
    set_active(seeded_db, seed.DIRECTOR, True)
    for _ in range(2):
        entry.sweep(datetime.now(KST), "api")
    report, = [c for c in cards_of(seeded_db, reported) if c["kind"] == "director_report" and c["status"] == "pending"]
    with seeded_db.connect() as conn:
        assert conn.execute(text("""
            SELECT kind,recipient_id,card_id FROM notifications WHERE request_id=:id
              AND kind IN ('reassigned','director_report') AND card_id IN (:reply,:report) ORDER BY kind
        """), dict(id=reported, reply=cid, report=report["id"])).all() == [
            ("director_report", seed.DIRECTOR, report["id"]), ("reassigned", seed.TEACHER_OTHER, cid)]
    assert [user for user, _ in parent_notices(seeded_db, reported)] == [seed.TEACHER]


@pytest.mark.parametrize("after_report,absent", [(True, False), (False, False), (True, True)],
                         ids=["reopened", "initial", "unassigned"])
def test_question_during_notice_classification(seeded_db, evidence, request, after_report, absent):
    notice = "[TEST] 확인했습니다."
    rid = request.getfixturevalue("reported") if after_report else None
    with seeded_db.begin() as conn:
        if after_report:
            commands.append_message(conn, seed.ORG, rid, seed.PARENT, notice)
        else:
            rid = start(conn, body=notice)
    save, sent = dispatch._save, []

    def ask_before_save(*args):
        if sent:
            return save(*args)
        sent.append(True)
        if absent:
            set_active(seeded_db, seed.TEACHER, False)
        with seeded_db.begin() as conn:
            req = commands.get_request(conn, seed.ORG, rid)
            # 원장에게 보고한 질문이 남아 있으면 "확인했습니다"만 와도 답할 글이에요.
            assert (req["intent"], req["status"]) == (("ask", "classified") if after_report else ("notice", "awaiting_review"))
            commands.append_message(conn, seed.ORG, rid, seed.PARENT, QUESTION)
        save(*args)

    with patch.object(dispatch, "_save", ask_before_save):
        run(seeded_db, rid, SimpleNamespace(json=lambda *_: {"intent": "notice"}))
    run(seeded_db, rid)
    replies = [c for c in cards_of(seeded_db, rid) if c["status"] != "rejected"]
    assert [(c["kind"], c["status"]) for c in replies] == [
        ("reply_draft", "unassigned" if absent else "pending")] * (2 if after_report else 1)
    (recipient, cid), = parent_notices(seeded_db, rid)
    assert recipient == (seed.DIRECTOR if absent else seed.TEACHER) and cid in [c["id"] for c in replies]


@pytest.mark.parametrize("absent", [False, True])
def test_legacy_notice_followup_after_switch(db_client, seeded_db, monkeypatch, absent):
    switch(monkeypatch, "legacy")
    if absent:
        set_active(seeded_db, seed.TEACHER, False)
    rid, _ = queued("[TEST] 확인했습니다.")
    monkeypatch.setattr(agent_stub, "classify_request", lambda *_: {"intent": "notice"})
    agent_stub.run_request(rid)
    reply, = cards_of(seeded_db, rid)
    switch(monkeypatch, "a")
    post(db_client, rid, QUESTION)
    with seeded_db.connect() as conn:
        assert store.started_design(conn, "request", rid) == "legacy"
        assert commands.get_request(conn, seed.ORG, rid)["intent"] == "notice"
    assert cards_of(seeded_db, rid) == [reply]
    expected = (seed.DIRECTOR, None) if absent else (seed.TEACHER, reply["id"])
    assert parent_notices(seeded_db, rid) == [expected]
