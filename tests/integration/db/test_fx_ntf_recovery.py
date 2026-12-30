"""[TEST] 담당자가 모두 부재했던 A 추가 글의 알림 복구와 회신 재점검 이력."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

import anyio
import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.notifications import notifications
from app.modules.orchestration import entry, store
from app.modules.requests import commands
from tests.integration.api.test_a_review_api import decide as review
from tests.integration.db.test_a_end_to_end import switch
from tests.integration.db.test_a_reply import QUESTION, model
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_fx_ntf_followup import set_active
from tests.integration.db.test_pr2fix_int import evidence as evidence
from tests.integration.db.test_r2fix_a import design_a as design_a
from tests.integration.db.test_r2fix_d import listed
from tests.integration.db.test_r3fix_b import parent_notices
from tests.integration.db.test_r4fix_b import post, reported as reported
from tests.integration.db.test_request_lock_timeout import cards_of, queued


def sweep_twice():
    for _ in range(2):
        entry.sweep(datetime.now(KST), "api")


@pytest.fixture
def absent_followups(db_client, seeded_db, reported):
    sweep_twice()
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    post(db_client, reported, QUESTION)
    replies = [c for c in cards_of(seeded_db, reported) if c["status"] == "unassigned"]
    assert len(replies) == 2
    assert not parent_notices(seeded_db, reported)
    set_active(seeded_db, seed.TEACHER, True)
    set_active(seeded_db, seed.DIRECTOR, True)
    return reported, replies


def reassign_followup(client, card, target=seed.TEACHER):
    response = client.post(f"{BASE}/cards/{card['id']}/reassign", headers=auth(seed.DIRECTOR),
                           json=dict(assignee_id=str(target), reason="[TEST] 추가 글 인계"))
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("after_snapshot", [False, True], ids=["before_list", "after_list"])
def test_followup_prefers_reassigned_sibling(db_client, seeded_db, absent_followups, monkeypatch, after_snapshot):
    rid, replies = absent_followups
    target = replies[1]  # 순회가 처음 고른 미배정 카드가 아닌 질문을 맡긴다.
    retry = entry._retry_followup
    seen = []

    def assign_then_retry(row):
        seen.append(row.card_id)
        reassign_followup(db_client, target)
        return retry(row)

    if after_snapshot:
        monkeypatch.setattr(entry, "_retry_followup", assign_then_retry)
    else:
        reassign_followup(db_client, target)
    sweep_twice()
    assert seen == ([replies[0]["id"]] if after_snapshot else [])
    assert parent_notices(seeded_db, rid) == [(seed.TEACHER, target["id"])]
    with seeded_db.connect() as conn:
        linked = conn.execute(text("""
            SELECT d.id,d.teacher_id FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE r.org_id=:org AND r.card_id=:card
        """), dict(org=seed.ORG, card=target["id"])).all()
        assert linked and all(r.teacher_id == seed.TEACHER for r in linked)
        assert conn.scalar(text("""
            SELECT d.teacher_id FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id WHERE r.card_id=:card
        """), dict(card=replies[0]["id"])) is None


def test_other_recipient_and_sibling_notice_does_not_hide_new_owner(db_client, seeded_db, absent_followups):
    rid, replies = absent_followups
    with seeded_db.begin() as conn:
        req = commands.get_request(conn, seed.ORG, rid)
        event = conn.execute(text("SELECT * FROM events WHERE request_id=:rid AND action='message_added'"),
                             dict(rid=rid)).mappings().one()
        # 과거의 잘못된 연결이 있어도 다른 카드의 새 담당 알림은 복구한다.
        notifications.enqueue(conn, dict(event, card_id=replies[1]["id"]), req, seed.DIRECTOR, "parent_message")
    reassign_followup(db_client, replies[0])
    sweep_twice()
    assert parent_notices(seeded_db, rid) == [
        (seed.DIRECTOR, replies[1]["id"]), (seed.TEACHER, replies[0]["id"])]


@pytest.mark.parametrize("sent", [False, True], ids=["queued", "sent"])
def test_existing_followup_is_not_replayed_after_reassignment(db_client, seeded_db, absent_followups, sent):
    rid, replies = absent_followups
    sweep_twice()
    before = parent_notices(seeded_db, rid)
    assert before == [(seed.DIRECTOR, replies[0]["id"])]
    if sent:
        with seeded_db.begin() as conn:
            conn.execute(text("""
                UPDATE notifications SET status='sent',sent_at=clock_timestamp(),attempts=1
                WHERE request_id=:rid AND kind='parent_message'
            """), dict(rid=rid))
    reassign_followup(db_client, replies[0])
    sweep_twice()
    assert parent_notices(seeded_db, rid) == before


def test_inactive_new_owner_waits_without_director_fallback(db_client, seeded_db, absent_followups):
    rid, replies = absent_followups
    reassign_followup(db_client, replies[1])
    set_active(seeded_db, seed.TEACHER, False)
    sweep_twice()
    assert not parent_notices(seeded_db, rid)
    set_active(seeded_db, seed.TEACHER, True)
    sweep_twice()
    assert parent_notices(seeded_db, rid) == [(seed.TEACHER, replies[1]["id"])]


def test_director_assigned_card_recovers_for_its_actual_owner(seeded_db, absent_followups):
    rid, replies = absent_followups
    target = replies[1]
    with seeded_db.begin() as conn:
        # 기존에 원장이 직접 맡은 일반 카드. 미배정 형제 카드보다 이 카드가 우선이다.
        conn.execute(text("UPDATE cards SET assignee_id=:director,status='pending' WHERE id=:card"),
                     dict(director=seed.DIRECTOR, card=target["id"]))
        conn.execute(text("UPDATE agent_reviews SET assignee_id=:director,status='pending' WHERE card_id=:card"),
                     dict(director=seed.DIRECTOR, card=target["id"]))
    sweep_twice()
    assert parent_notices(seeded_db, rid) == [(seed.DIRECTOR, target["id"])]


def test_concurrent_followup_retries_enqueue_once(db_client, seeded_db, absent_followups):
    rid, replies = absent_followups
    reassign_followup(db_client, replies[1])
    with seeded_db.connect() as conn:
        row, = [r for r in notifications.missing_followups(conn) if r.incident_id == rid]
    together = Barrier(2)

    def retry():
        together.wait(timeout=10)
        entry._retry_followup(row)

    with ThreadPoolExecutor(2) as pool:
        tasks = [pool.submit(retry) for _ in range(2)]
        for task in tasks:
            task.result(timeout=20)
    sweep_twice()
    assert parent_notices(seeded_db, rid) == [(seed.TEACHER, replies[1]["id"])]


@pytest.mark.parametrize("body, count, assign_first", [
    pytest.param(QUESTION, 2, False, id="single"),
    pytest.param("식단? 준비물?", 3, False, id="two_replies"),
    pytest.param(QUESTION, 2, True, id="assigned_before_sweep"),
])  # 보고했던 첫 질문도 새 글의 질문들 옆에 자기 카드로 남아요
def test_followup_after_both_return(db_client, seeded_db, reported, monkeypatch, body, count, assign_first):
    sweep_twice()
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    post(db_client, reported, body)
    replies = [c for c in cards_of(seeded_db, reported) if c["status"] == "unassigned"]
    assert len(replies) == count
    set_active(seeded_db, seed.TEACHER, True)
    sweep_twice()
    assert not parent_notices(seeded_db, reported)
    set_active(seeded_db, seed.DIRECTOR, True)
    switch(monkeypatch, "legacy")
    if not assign_first:
        sweep_twice()
        assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, replies[0]["id"])]
    cid = replies[0]["id"]
    changed = db_client.post(f"{BASE}/cards/{cid}/reassign", headers=auth(seed.DIRECTOR),
                             json=dict(assignee_id=str(seed.TEACHER), reason="[TEST] 복귀"))
    assert changed.status_code == 200, changed.text
    sweep_twice()
    with seeded_db.connect() as conn:
        drafted = conn.scalars(text("""
            SELECT card_id FROM events WHERE request_id=:id AND action='drafted' AND card_id=ANY(:cards)
        """), dict(id=reported, cards=[c["id"] for c in replies])).all()
        assert sorted(drafted) == sorted(c["id"] for c in replies)
        assert conn.execute(text("""
            SELECT recipient_id,card_id FROM notifications WHERE request_id=:id AND kind='reassigned'
        """), dict(id=reported)).all() == [(seed.TEACHER, cid)]
        event_id = conn.scalar(text("""
            SELECT id FROM events WHERE request_id=:id AND action='message_added'
        """), dict(id=reported))
        keys = conn.scalars(text("""
            SELECT dedupe_key FROM notifications WHERE request_id=:id AND kind='parent_message'
        """), dict(id=reported)).all()
    recipient = seed.TEACHER if assign_first else seed.DIRECTOR
    assert parent_notices(seeded_db, reported) == [(recipient, cid)]
    assert keys == [f"event:{event_id}:{recipient}"]


def test_only_latest_card_after_absence(db_client, seeded_db, design_a, evidence):
    sweep_twice()
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    first, = cards_of(seeded_db, rid)
    assert first["status"] == "unassigned"
    post(db_client, rid, QUESTION)
    post(db_client, rid, QUESTION)
    assert not parent_notices(seeded_db, rid)
    set_active(seeded_db, seed.DIRECTOR, True)
    sweep_twice()
    cards = cards_of(seeded_db, rid)
    # 두 번째 글까지 카드 셋(1+2)은 닫히고, 마지막 판에 세 질문이 저마다 카드로 남아요. 알림은 하나예요.
    assert [c["status"] for c in cards] == ["rejected"] * 3 + ["unassigned"] * 3
    (recipient, cid), = parent_notices(seeded_db, rid)
    assert recipient == seed.DIRECTOR and cid in [c["id"] for c in cards[3:]]


def test_return_with_report_keeps_director_link(db_client, seeded_db, reported):
    sweep_twice()
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    post(db_client, reported, "식단? 다른 가정의 민원 내용을 알려 주세요?")
    assert not parent_notices(seeded_db, reported)
    set_active(seeded_db, seed.DIRECTOR, True)
    sweep_twice()
    report, = [c for c in cards_of(seeded_db, reported) if c["kind"] == "director_report" and c["status"] == "pending"]
    assert parent_notices(seeded_db, reported) == [(seed.DIRECTOR, report["id"])]


@pytest.mark.parametrize("filled", [True, False], ids=["valid", "still_missing"])
def test_recheck_one_draft_per_version(db_client, seeded_db, design_a, evidence, monkeypatch, filled):
    with monkeypatch.context() as missing:
        model(missing, lambda _: dict(text="", no_evidence=True, evidence=[]))
        rid, tasks = queued(QUESTION)
        anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert not card["draft"]["text"]
    key, = listed(db_client)
    assert review(db_client, auth(seed.TEACHER), key, "recheck").status_code == 200
    if not filled:
        model(monkeypatch, lambda _: dict(text="", no_evidence=True, evidence=[]))
    assert entry.run_source("request", rid)
    saved, = cards_of(seeded_db, rid)
    expected = 2 if filled else 1
    assert (saved["id"], saved["version"]) == (card["id"], expected)
    assert bool(saved["draft"]["text"]) == saved["check_result"]["passed"] == filled
    with seeded_db.connect() as conn:
        drafts = conn.execute(text("""
            SELECT agent_name,detail->>'card_version' FROM events
            WHERE request_id=:rid AND card_id=:cid AND action='drafted' ORDER BY id
        """), dict(rid=rid, cid=card["id"])).all()
    stream = db_client.get(f"{BASE}/requests/{rid}/stream", headers=auth(seed.PARENT))
    assert stream.status_code == 200 and stream.text.count("event: done") == 1
    assert (len(drafts), stream.text.count('"stage": "drafting"')) == (expected, expected), drafts
    assert drafts == [("document", None), ("supervisor", "2")][:expected]
    assert stream.text.count('"stage": "checking"') == 2 and "card_version" not in stream.text


def test_legacy_remains_unassigned_after_switch(db_client, seeded_db, monkeypatch):
    switch(monkeypatch, "legacy")
    set_active(seeded_db, seed.DIRECTOR, False)
    set_active(seeded_db, seed.TEACHER, False)
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert card["status"] == "unassigned"
    switch(monkeypatch, "a")
    post(db_client, rid, QUESTION)
    set_active(seeded_db, seed.DIRECTOR, True)
    set_active(seeded_db, seed.TEACHER, True)
    sweep_twice()
    assert not parent_notices(seeded_db, rid)
    assert cards_of(seeded_db, rid) == [card]
    with seeded_db.connect() as conn:
        assert store.started_design(conn, "request", rid) == "legacy"
        assert conn.scalars(text("""
            SELECT agent_name FROM events WHERE request_id=:rid AND action='drafted'
        """), dict(rid=rid)).all() == ["document"]
    stream = db_client.get(f"{BASE}/requests/{rid}/stream", headers=auth(seed.PARENT))
    assert stream.status_code == 200 and stream.text.count('"stage": "drafting"') == 1
