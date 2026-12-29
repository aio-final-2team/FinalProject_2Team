"""[TEST] 감독 배정(A)으로 시작한 글도 반 담당이 바뀌면 카드·배정·검토·이어 쓴 글이 함께 새 담임에게 간다."""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import config, users
from app.core.errors import ApiError
from app.mock import seed
from app.modules.accounts import onboarding
from app.modules.cards import commands as cards
from app.modules.orchestration import entry
from app.modules.requests import commands as intake, ports
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth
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


@pytest.mark.parametrize("made", [True, False])
@pytest.mark.parametrize("steps", [(put, remove), (remove, put), (remove, "outside", put), (remove, "outside", lambda: put(False))])
def test_consultation_preparation_goes_with_the_booking(db_client, seeded_db, monkeypatch, made, steps):
    """[TEST] 확정 상담을 넘기면 준비도 새 담임 것이 되고, 옛 담임의 상담 기록과 그 건수는 넘어가지 않는다."""
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr("app.core.jobs.dispatch_prep", lambda *args: None)
    rid, (cid,), _ = prepare(seeded_db, "consultation")
    slot = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()["consultation"]["slots"][0]["id"]
    assert db_client.post(f"{BASE}/requests/{rid}/slot-choices", headers=auth(seed.PARENT),
                          json=dict(slot_ids=[slot])).status_code == 200
    response = db_client.post(f"{BASE}/cards/{cid}/bookings", headers=auth(seed.TEACHER), json=dict(version=1, slot_id=slot))
    assert response.status_code == 200, response.text
    bid = response.json()["booking"]["id"]
    url = f"{BASE}/staff/instructions/{bid}/preparation?find=false"
    if made:
        assert entry.run_source("consult_prep", bid)
        assert db_client.get(url, headers=auth(seed.TEACHER)).status_code == 200
        with seeded_db.begin() as conn:
            conn.execute(text("""UPDATE agent_reviews SET payload='{"summary":"[TEST] 이전 확정 기록 7건","changes":{"seen":"x","items":[]}}'
                                 WHERE purpose='consult_prep'"""))
    for step in steps:
        if step == "outside":  # 원장이 반에 넣기 전에 먼저 맡겼다. 반에 들어올 때까지는 준비를 못 본다
            reassign(db_client, cid, seed.TEACHER_AIDE)
            if not made:
                with pytest.raises(ApiError):  # 배정은 열린 채 남아 반에 들어온 뒤 다시 돈다
                    entry.run_source("consult_prep", bid)
            for person in (seed.TEACHER, seed.TEACHER_AIDE):
                assert db_client.get(url, headers=auth(person)).status_code == 404
        else:
            step()
    if not made:
        assert entry.run_source("consult_prep", bid)
    assert db_client.get(url, headers=auth(seed.TEACHER)).status_code == 404
    memo = db_client.get(url, headers=auth(seed.TEACHER_AIDE))
    assert memo.status_code == 200, memo.text
    with seeded_db.connect() as conn:
        review, = conn.execute(text("SELECT assignee_id,payload FROM agent_reviews WHERE purpose='consult_prep'")).all()
    assert review.assignee_id == seed.TEACHER_AIDE
    assert list(review.payload) == ["summary"] and "이전 확정 기록 0건" in review.payload["summary"]
