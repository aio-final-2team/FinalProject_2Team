"""[TEST] 사람 결정, 보류 해제, 회수, 검토 판 교체를 실제 행에서 확인한다."""


import pytest
from sqlalchemy import text
from app.core.pii_fields import event_query

from app.core.log_policy import fingerprint
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, HoldCode
from tests.integration.api.test_a_review_api import decide, prepare, request_source
from tests.integration.db.test_a_decisions import prepare as make_cards
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_cards import auth

ORG = seed.ORG
PRIVATE = "[TEST] 어린이 상담 내용"


def details(engine, action):
    with engine.connect() as conn:
        rows = list(conn.scalars(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE org_id=:org AND action=:action
                                        ORDER BY id"""), dict(org=ORG, action=action)))
    assert PRIVATE not in str(rows)
    return rows


@pytest.mark.parametrize("action", ("confirm", "recheck", "create_followup"))
def test_decision_reason_is_optional_and_private(db_client, seeded_db, action):
    if action == "confirm":
        source = request_source("db", "consultation")
        rid = prepare("consultation", "consult_slots", hold=HoldCode.RISK, source=source)
    elif action == "create_followup":
        rid = prepare("consultation", "consult_slots", source=request_source("db"))
    else:
        rid = prepare()
    teacher = auth(seed.TEACHER)
    assert decide(db_client, teacher, rid, action, reason_code=PRIVATE).status_code == 422
    response = decide(db_client, teacher, rid, action, reason_code="policy", reason_text=PRIVATE)
    assert response.status_code == 200
    assert set(response.json()) == {"action", "id", "version", "followup_request_id"}
    assert decide(db_client, teacher, rid, action).json() == response.json()
    row, = [d for d in details(seeded_db, "checked") if d.get("review_id") == str(rid)]
    assert (row["reason_code"], row["reason_fingerprint"]) == ("policy", fingerprint(PRIVATE))
    if action == "confirm":
        assert details(seeded_db, "resumed")[-1]["release_reason"] == "confirm"


def test_expired_claim_only_once(seeded_db):
    _, _, (key,) = make_cards(seeded_db)
    with seeded_db.begin() as conn:
        assert store.reopen_dispatch(conn, ORG, key)
        until = deadline(conn)
        claim = store.claim(conn, ORG, key, until)
        assert store.recover_expired(conn, ORG, until) == [key]
        assert store.recover_expired(conn, ORG, until) == []
    row, = details(seeded_db, "dispatch_recovered")
    assert (row["dispatch_id"], row["previous_attempt"], row["attempt"]) == (
        str(key), claim.attempt, claim.attempt + 1)


@pytest.mark.parametrize("reject", [True, False])
def test_redraft_fingerprints_actual_previous_review(seeded_db, reject):
    _, (cid,), (key,) = make_cards(seeded_db)
    with seeded_db.begin() as conn:
        before, = cards.reviews(conn, ORG, key)
        if reject:
            conn.execute(text("UPDATE cards SET status='rejected' WHERE id=:id"), dict(id=cid))
            draft = CardDraft("reply_draft", before["purpose"], {"text": PRIVATE})
            new = cards.save_card(conn, ORG, key, draft)
            assert new != cid and cards.save_card(conn, ORG, key, draft) == new
        else:
            cards.update_card(conn, ORG, cid, 1, dict(draft={"text": PRIVATE}))
        current, = cards.reviews(conn, ORG, key)
        assert current["version"] == before["version"] + 1
    row, = details(seeded_db, "review_redrafted")
    assert row["review_id"] == str(before["id"])
    assert row["prev_payload_hash"] == fingerprint(before["payload"])["sha"]
    assert row["version_from"] == before["version"] and row["version_to"] == current["version"]
    assert "[TEST] 답" not in str(row)


def test_explicit_admin_referral_only_once(db_client, seeded_db):
    source = request_source("db")
    rid = prepare("inquiry", "director_report", hold=HoldCode.OUT_OF_SCOPE, source=source)
    for _ in range(2):
        response = decide(db_client, auth(seed.DIRECTOR), rid, "confirm",
                          reason_code="admin_referral", reason_text=PRIVATE)
        assert response.status_code == 200
    rows = [d for d in details(seeded_db, "assigned") if d.get("route_code") == "admin"]
    assert len(rows) == 1 and rows[0]["review_id"] == str(rid)
