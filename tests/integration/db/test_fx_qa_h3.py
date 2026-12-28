"""[TEST] 근거가 없는 회신도 사람이 고친 답은 보내고 원장 보고는 열어요."""
import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Hold, HoldCode
from tests.integration.db.test_a_decisions import ORG, decide, prepare
from tests.integration.db.test_cards import BASE, auth


def held(engine, kind="inquiry", code=HoldCode.ANSWER_GAP):
    rid, (cid,), (key,) = prepare(engine, kind)
    with engine.begin() as conn:
        hid = store.add_hold(conn, ORG, key, Hold(code, "[TEST] 근거 없음"))
    return rid, cid, hid


def listed(client, cid):
    items = client.get(BASE + "/staff/reviews", headers=auth(seed.TEACHER)).json()["items"]
    return next(r for r in items if r["target"]["card_id"] == str(cid))


def test_manual_reply_releases_gap_and_parent_sees_sent_reply(db_client, seeded_db):
    rid, cid, hid = held(seeded_db)
    answer = "[TEST] 선생님이 직접 확인한 답이에요."
    response = decide(db_client, cid, "edit_approve", edited_content={"text": answer})
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "sent_or_booked"
    detail = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert detail["messages"][-1]["body"] == answer
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_by FROM agent_holds WHERE id=:id"), dict(id=hid)) == seed.TEACHER


@pytest.mark.parametrize("kind,code,here", [("inquiry", HoldCode.ANSWER_GAP, True), ("complaint", HoldCode.ANSWER_GAP, True),
                                            ("inquiry", HoldCode.RISK, True), ("inquiry", HoldCode.TOOL_FAILURE, False)])
def test_review_list_says_whether_the_inbox_can_finish_the_reply(db_client, seeded_db, kind, code, here):
    """W-4: 목록이 알려 준 값과 실제로 누른 결과가 같아요. 사유 글에 적힌 코드는 보지 않아요."""
    rid, cid, hid = held(seeded_db, kind, code)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_holds SET reason='[TEST] H2 · H9 도구 장애' WHERE id=:id"), dict(id=hid))
    item = listed(db_client, cid)
    assert item.get("can_resolve_in_inbox", False) is here
    assert "confirm_resolves" not in item  # 확인만으로는 보류가 풀리지 않아요
    if code == HoldCode.RISK:
        response = db_client.post(f"{BASE}/cards/{cid}/reclassify", headers=auth(seed.TEACHER),
                                  json=dict(version=1, risk_level="normal", reason="[TEST] 담임 판단"))
    else:
        response = decide(db_client, cid, "edit_approve", edited_content={"text": "[TEST] 직접 쓴 답"})
    assert response.status_code == (200 if here else 409), response.text


def test_a_hold_on_another_dispatch_of_the_same_card_blocks_the_inbox(db_client, seeded_db):
    """같은 카드의 다른 배정에 도구 장애가 있으면 보내기가 막혀요. 근거 부족만 있는 쪽에도 못 끝낸다고 알려요."""
    _, (cid, _), (key, other) = prepare(seeded_db, count=2)
    with seeded_db.begin() as conn:
        store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 없음"))
        store.add_hold(conn, ORG, other, Hold(HoldCode.TOOL_FAILURE, "[TEST] 도구 장애"))
        conn.execute(text("UPDATE agent_reviews SET card_id=:card WHERE dispatch_id=:key"), dict(card=cid, key=other))
    rows = [r for r in db_client.get(BASE + "/staff/reviews", headers=auth(seed.TEACHER)).json()["items"]
            if r["target"]["card_id"] == str(cid)]
    assert sorted(r["hold_codes"] for r in rows) == [["H2"], ["H3"]]
    assert not any("can_resolve_in_inbox" in r for r in rows)
    assert decide(db_client, cid, "edit_approve", edited_content={"text": "[TEST] 직접 쓴 답"}).status_code == 409


def test_gap_does_not_block_escalation(db_client, seeded_db):
    _, cid, _ = held(seeded_db, "complaint")
    response = decide(db_client, cid, "escalate")
    assert response.status_code == 200, response.text
    assert response.json()["request"]["status"] == "escalated"
    assert response.json()["next_card_id"]


@pytest.mark.parametrize("code", [HoldCode.DATE_CONFLICT, HoldCode.TOOL_FAILURE,
                                  HoldCode.PHOTO_CONSENT, HoldCode.EMPTY_CLOSE])
@pytest.mark.parametrize("choice", ["edit_approve", "escalate"])
def test_other_holds_still_block(db_client, seeded_db, code, choice):
    _, cid, _ = held(seeded_db, code=code)
    response = decide(db_client, cid, choice, edited_content={"text": "[TEST] 직접 쓴 답"})
    assert response.status_code == 409


@pytest.mark.parametrize("choice,content", [("approve", None), ("edit_approve", {"text": "[TEST] 답 0"})])
def test_unchanged_reply_keeps_gap(db_client, seeded_db, choice, content):
    _, cid, hid = held(seeded_db)
    response = decide(db_client, cid, choice, edited_content=content)
    assert response.status_code == 409
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_at FROM agent_holds WHERE id=:id"), dict(id=hid)) is None


@pytest.mark.parametrize("reject_first", [False, True])
def test_escalated_gap_survives_director_instruction_until_manual_reply(db_client, seeded_db, reject_first):
    rid, cid, hid = held(seeded_db, "complaint")
    escalated = decide(db_client, cid, "escalate")
    assert escalated.status_code == 200, escalated.text
    report = escalated.json()["next_card_id"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_at FROM agent_holds WHERE id=:id"), dict(id=hid)) is None
    instructed = db_client.post(f"{BASE}/cards/{report}/instructions", headers=auth(seed.DIRECTOR),
                                json=dict(version=1, instruction="[TEST] 확인한 내용을 직접 안내해 주세요."))
    assert instructed.status_code == 200, instructed.text
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT released_at FROM agent_holds WHERE id=:id"), dict(id=hid)) is None
    version = 2
    if reject_first:
        rejected = decide(db_client, cid, "reject", version=version, reason_code="tone")
        assert rejected.status_code == 200, rejected.text
        cid, version = rejected.json()["next_card_id"], 1
        with seeded_db.connect() as conn:
            assert conn.scalar(text("SELECT released_at FROM agent_holds WHERE id=:id"), dict(id=hid)) is None
    sent = decide(db_client, cid, "edit_approve", version=version, edited_content={"text": "[TEST] 원장 지시 뒤 직접 쓴 답"})
    assert sent.status_code == 200, sent.text
    parent = db_client.get(f"{BASE}/requests/{rid}", headers=auth(seed.PARENT)).json()
    assert parent["messages"][-1]["body"] == "[TEST] 원장 지시 뒤 직접 쓴 답"
    assert parent["request"]["status"] == "sent_or_booked"
