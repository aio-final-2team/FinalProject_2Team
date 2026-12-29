"""[TEST] 감독 배정(A)으로 시작한 글도 반 담당이 바뀌면 카드·배정·검토·이어 쓴 글이 함께 새 담임에게 간다."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.mock import seed
from app.modules.accounts import onboarding
from app.modules.cards import commands as cards
from app.modules.requests import commands as intake, ports
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_fx_keep_reassigned import add_message, new_card, reassign


def put(homeroom=True):
    onboarding.assign_staff(users.get_user(seed.DIRECTOR), seed.CLASS_STAR, seed.TEACHER_AIDE, homeroom)


def remove():
    onboarding.remove_staff(users.get_user(seed.DIRECTOR), seed.CLASS_STAR, seed.TEACHER)


@pytest.mark.parametrize("steps,expected", [((put, remove), seed.TEACHER_AIDE), ((remove, put), seed.TEACHER_AIDE),
                                            ((remove,), None)])
@pytest.mark.parametrize("given", [False, True])
def test_card_review_and_next_message_follow(db_client, seeded_db, steps, expected, given):
    rid, (cid,), (key,) = prepare(seeded_db)
    if given:  # 원장이 그 선생님을 콕 집어 맡긴 이력이 있어도 뺀 뒤에는 돌아가지 않는다
        reassign(db_client, cid, seed.TEACHER_OTHER)
        reassign(db_client, cid, seed.TEACHER)
    for step in steps:
        step()
    with seeded_db.connect() as conn:
        card, review = cards.get_card(conn, seed.ORG, cid), cards.reviews(conn, seed.ORG, key)[0]
        assert card["assignee_id"] == review["assignee_id"] == expected
        assert card["status"] == review["status"] == ("pending" if expected else "unassigned")
    version = add_message(db_client, rid)
    with seeded_db.begin() as conn:
        root, card = new_card(conn, rid, version)
        assert root["teacher_id"] == card["assignee_id"] == expected


def test_new_homeroom_sends_the_reply(db_client, seeded_db):
    _, (cid,), _ = prepare(seeded_db)
    put()
    remove()
    assert decide(db_client, cid, version=2, actor=seed.TEACHER).status_code == 404
    assert decide(db_client, cid, version=2, actor=seed.TEACHER_AIDE).status_code == 200


def test_letter_still_being_drafted_becomes_the_new_teachers_card(seeded_db):
    with seeded_db.begin() as conn:
        req, _ = intake.intake(conn, users.get_user(seed.PARENT), design="a", type="inquiry", child_id=seed.CHILD,
                               body="[TEST] 문의", client_request_id=str(uuid4()), trace_id="[TEST]")
        version = conn.scalar(text("SELECT input_version FROM agent_dispatch WHERE incident_id=:id"), dict(id=req["id"]))
    put()
    remove()
    with seeded_db.begin() as conn:
        assert ports.get_request(conn, seed.ORG, req["id"])["assignee_id"] == seed.TEACHER_AIDE
        root, card = new_card(conn, req["id"], version)
        assert root["teacher_id"] == card["assignee_id"] == seed.TEACHER_AIDE


def test_consultation_slots_move(db_client, seeded_db):
    _, (cid,), _ = prepare(seeded_db, "consultation")
    put()
    remove()
    with seeded_db.connect() as conn:
        assert cards.get_card(conn, seed.ORG, cid)["assignee_id"] == seed.TEACHER_AIDE
        assert set(conn.scalars(text("SELECT teacher_id FROM consultation_slots WHERE card_id=:id AND status='proposed'"),
                                dict(id=cid))) == {seed.TEACHER_AIDE}
