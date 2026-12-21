"""[TEST] 원장 재배정은 새 보호자 입력에도 유지하고 유효하지 않으면 담임으로 돌아간다."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.core import config
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.documents import reply_service
from app.modules.orchestration.interfaces import CardDraft, Incident, Scope, WorkItem
from app.modules.requests import ports
from tests.integration.db.test_a_decisions import prepare
from tests.integration.db.test_cards import BASE, auth, create


def reassign(client, cid, target=seed.TEACHER_OTHER):
    response = client.post(f"{BASE}/cards/{cid}/reassign", headers=auth(seed.DIRECTOR),
                           json=dict(assignee_id=str(target), reason="[TEST] 부재 담당 인계"))
    assert response.status_code == 200, response.text


def add_message(client, rid):
    response = client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT),
                           json=dict(body="[TEST] 추가로 확인 부탁드려요."))
    assert response.status_code == 201, response.text
    return response.json()["message"]["id"]


def new_card(conn, rid, version, kind="inquiry", manual=False):
    root = conn.execute(text("""
        SELECT * FROM agent_dispatch WHERE incident_id=:rid AND input_version=:version AND seq IS NULL
    """), dict(rid=rid, version=version)).mappings().one()
    until = datetime.now(KST) + timedelta(minutes=3)
    key, = store.register_items(conn, seed.ORG, store.claim(conn, seed.ORG, root["id"], until), (WorkItem(1, kind),))
    draft = CardDraft("consult_slots" if manual else "reply_draft", "manual" if manual else kind, {})
    cid = cards.save_card(conn, seed.ORG, key, draft)
    return root, cards.get_card(conn, seed.ORG, cid)


@pytest.mark.parametrize("change", ["none", "homeroom_changed", "inactive", "not_teacher", "left_org", "no_homeroom"])
def test_reassigned_new_message_keeps_valid_teacher(db_client, seeded_db, change):
    rid, (cid,), _ = prepare(seeded_db)
    reassign(db_client, cid)
    expected = seed.TEACHER_OTHER
    with seeded_db.begin() as conn:
        if change == "homeroom_changed":
            conn.execute(text("UPDATE classroom_staff SET valid_to=CURRENT_DATE-1 WHERE user_id=:id"),
                         dict(id=seed.TEACHER))
        if change in ("inactive", "not_teacher", "left_org", "no_homeroom"):
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER_OTHER))
            expected = seed.TEACHER
        if change == "not_teacher":
            conn.execute(text("UPDATE users SET is_active=true,role='parent' WHERE id=:id"), dict(id=seed.TEACHER_OTHER))
        if change == "left_org":
            conn.execute(text("DELETE FROM classroom_staff WHERE user_id=:id"), dict(id=seed.TEACHER_OTHER))
            # 탈퇴 계정은 같은 원 FK를 보존한 채 비활성으로 남는다.
        if change == "no_homeroom":
            conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER))
            expected = None
    version = add_message(db_client, rid)
    with seeded_db.begin() as conn:
        req = ports.get_request(conn, seed.ORG, rid)
        assert req["assignee_id"] == expected
        root, card = new_card(conn, rid, version)
        assert root["teacher_id"] == card["assignee_id"] == expected
        recipients = conn.scalars(text("""
            SELECT recipient_id FROM notifications WHERE request_id=:rid AND kind='parent_message'
        """), dict(rid=rid)).all()
        assert recipients == ([expected] if expected else [])
        assert card["status"] == ("pending" if expected else "unassigned")
        assert len(ports.messages(conn, seed.ORG, rid)) == 2
        assert not conn.scalar(text("SELECT 1 FROM approvals WHERE card_id=:id"), dict(id=card["id"]))


def test_without_reassignment_new_message_uses_current_homeroom(db_client, seeded_db):
    rid, _, _ = prepare(seeded_db)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE classroom_staff SET valid_to=CURRENT_DATE-1 WHERE user_id=:id"),
                     dict(id=seed.TEACHER))
        conn.execute(text("UPDATE classroom_staff SET classroom_id=:room WHERE user_id=:id"),
                     dict(room=seed.CLASS_STAR, id=seed.TEACHER_OTHER))
    version = add_message(db_client, rid)
    with seeded_db.begin() as conn:
        assert ports.get_request(conn, seed.ORG, rid)["assignee_id"] == seed.TEACHER_OTHER
        root, card = new_card(conn, rid, version)
        assert root["teacher_id"] == card["assignee_id"] == seed.TEACHER_OTHER
        recipients = conn.scalars(text("SELECT recipient_id FROM notifications WHERE request_id=:rid AND kind='parent_message'"),
                                  dict(rid=rid)).all()
        assert recipients == [seed.TEACHER_OTHER]


def test_reassigned_manual_confirmation_uses_same_teacher(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db, kind="consultation", question=True)
    reassign(db_client, cid)
    version = add_message(db_client, rid)
    with seeded_db.begin() as conn:
        root, card = new_card(conn, rid, version, kind="consultation", manual=True)
        assert root["teacher_id"] == card["assignee_id"] == seed.TEACHER_OTHER
        assert ports.get_request(conn, seed.ORG, rid)["assignee_id"] == seed.TEACHER_OTHER


def test_latest_reassignment_wins(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db)
    reassign(db_client, cid)
    reassign(db_client, cid, seed.TEACHER)
    version = add_message(db_client, rid)
    with seeded_db.begin() as conn:
        root, card = new_card(conn, rid, version)
        assert root["teacher_id"] == card["assignee_id"] == seed.TEACHER


def test_reassigned_teacher_can_read_exact_request_input(db_client, seeded_db):
    rid, (cid,), _ = prepare(seeded_db)
    reassign(db_client, cid)
    version = add_message(db_client, rid)
    target = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, datetime.now(KST).date(),
                   teacher_id=seed.TEACHER_OTHER, child_id=seed.CHILD, guardian_id=seed.PARENT)
    incident = Incident(seed.ORG, rid, "request", rid, version, "inquiry", target, "[TEST]")
    with seeded_db.connect() as conn:
        result = reply_service.request_input(conn, incident)
        assert result["teacher_id"] == seed.TEACHER_OTHER
        assert "추가로 확인 부탁드려요." in result["body"]


def test_legacy_started_request_keeps_develop_reassignment(db_client, seeded_db, monkeypatch):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="legacy"))
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    rid, cid = create(db_client, "inquiry")
    reassign(db_client, cid)
    # 설정이 A로 바뀌어도 legacy로 시작한 사건의 카드와 배정은 그대로다.
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    version = add_message(db_client, rid)
    with seeded_db.connect() as conn:
        assert ports.get_request(conn, seed.ORG, rid)["assignee_id"] == seed.TEACHER_OTHER
        assert cards.get_card(conn, seed.ORG, cid)["assignee_id"] == seed.TEACHER_OTHER
        assert not conn.scalar(text("SELECT 1 FROM agent_dispatch WHERE incident_id=:rid"), dict(rid=rid))
        assert ports.messages(conn, seed.ORG, rid)[-1]["id"] == version
        assert conn.scalars(text("SELECT recipient_id FROM notifications WHERE request_id=:rid AND kind='parent_message'"),
                            dict(rid=rid)).all() == [seed.TEACHER_OTHER]
