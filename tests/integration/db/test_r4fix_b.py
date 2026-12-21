"""[TEST] 추가 글 알림이 접수를 다시 연 글과 새 카드의 수신자별로 한 번씩 도착한다."""

from datetime import datetime

import anyio
import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text

from app import backend
from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import entry
from app.modules.requests import commands
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_a_sources import upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_int import QUESTION, evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_request_lock_timeout import cards_of, queued


@pytest.fixture
def reported(db_client, seeded_db, design_a, evidence):
    upload("[TEST] 식단은 비빔밥, 준비물은 물통")
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    reply, = cards_of(seeded_db, rid)
    raised = decide(db_client, reply["id"], "escalate")
    assert raised.status_code == 200, raised.text
    assert not parent_notices(seeded_db, rid)
    return rid


def post(client, rid, body):
    result = client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": body})
    assert result.status_code == 201, result.text


@pytest.mark.parametrize("classified", [False, True])
def test_queued_messages_notify_latest_card(seeded_db, reported, classified):
    tasks = BackgroundTasks()
    parent = users.get_user(seed.PARENT)
    backend.request_actions.message(parent, reported, "식단?", background_tasks=tasks)
    if classified:
        # 첫 글의 분류만 저장된 뒤 카드가 만들어지기 전에 다음 글이 온다.
        with seeded_db.begin() as conn:
            commands.save_classification(conn, seed.ORG, reported, {})
    backend.request_actions.message(parent, reported, QUESTION, background_tasks=tasks)
    anyio.run(tasks)
    reply, = [c for c in cards_of(seeded_db, reported) if c["status"] == "pending"]
    assert reply["kind"] == "reply_draft"
    assert parent_notices(seeded_db, reported) == [(seed.TEACHER, reply["id"])]


def test_message_before_first_card_does_not_notify(seeded_db, design_a, evidence):
    rid, tasks = queued(QUESTION)
    backend.request_actions.message(users.get_user(seed.PARENT), rid, QUESTION, background_tasks=tasks)
    anyio.run(tasks)
    reply, = cards_of(seeded_db, rid)
    assert reply["kind"] == "reply_draft"
    assert not parent_notices(seeded_db, rid)


@pytest.mark.parametrize("body", ["원비 결제해 주세요? 식단?", "식단? 원비 결제해 주세요?"])
def test_report_and_reply_notify_both_owners(db_client, seeded_db, reported, body):
    post(db_client, reported, body)
    pending = [c for c in cards_of(seeded_db, reported) if c["status"] == "pending"]
    assert sorted(c["kind"] for c in pending) == ["director_report", "reply_draft"]
    assert {c["assignee_id"] for c in pending} == {seed.TEACHER, seed.DIRECTOR}
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT status FROM requests WHERE id=:id"), dict(id=reported)) == "escalated"
    assert sorted(parent_notices(seeded_db, reported)) == sorted((c["assignee_id"], c["id"]) for c in pending)


@pytest.mark.parametrize("absent", [seed.DIRECTOR, seed.TEACHER], ids=["director_returns", "unassigned_reply"])
def test_followup_notifies_director_when_card_ready(db_client, seeded_db, reported, absent):
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=absent))
    if absent == seed.DIRECTOR:
        post(db_client, reported, "[TEST] 아이가 다쳤어요.")
        assert not parent_notices(seeded_db, reported)
        with seeded_db.begin() as conn:
            conn.execute(text("UPDATE users SET is_active=true WHERE id=:id"), dict(id=absent))
        for _ in range(2):
            entry.sweep(datetime.now(KST), "api")
        expected = ("director_report", "pending", seed.DIRECTOR)
    else:
        post(db_client, reported, QUESTION)
        expected = ("reply_draft", "unassigned", None)
    card, = [c for c in cards_of(seeded_db, reported) if c["status"] != "rejected"]
    assert (card["kind"], card["status"], card["assignee_id"]) == expected
    assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, card["id"])]
