"""[TEST] M065: 근거 부족(H3)·판단 필요(H6)·도구 장애(H7)로 멈춘 글도 담당 변경이 가능하고 멈춘 상태는 유지된다."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.schedule import KST
from app.mock import seed
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import Hold, HoldCode
from app.modules.requests import commands as intake
from tests.integration.api.helpers import err
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_cards import BASE, auth

ORG = seed.ORG
REVIEW_URL = BASE + "/staff/reviews"


def review_decide(client, headers, review_id, action="confirm", version=1):
    return client.post(f"{REVIEW_URL}/{review_id}/decisions", headers=headers, json={"version": version, "action": action})


def _reassign(client, cid, teacher=seed.TEACHER_OTHER, reason="[TEST] 담당 인계"):
    return client.post(
        f"{BASE}/cards/{cid}/reassign",
        headers=auth(seed.DIRECTOR),
        json=dict(assignee_id=str(teacher), reason=reason),
    )


def _open_holds(engine, dispatch_id):
    with engine.connect() as conn:
        return conn.scalars(
            text("SELECT code FROM agent_holds WHERE org_id=:org AND dispatch_id=:key AND released_at IS NULL ORDER BY code"),
            dict(org=ORG, key=dispatch_id),
        ).all()


def test_reassign_h3_keeps_hold_and_transfers_authority(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db, "complaint")
    with seeded_db.begin() as conn:
        store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 부족"))

    res = _reassign(db_client, cid)
    assert res.status_code == 200, res.text
    assert res.json()["card"]["assignee"]["id"] == str(seed.TEACHER_OTHER)
    assert _open_holds(seeded_db, key) == ["H3"]

    version = res.json()["card"]["version"]
    err(decide(db_client, cid, "edit_approve", version=version, actor=seed.TEACHER,
               edited_content={"text": "[TEST] 옛 담당 답"}), 403, "FORBIDDEN_ROLE")
    err(decide(db_client, cid, "approve", version=version, actor=seed.TEACHER_OTHER), 409, "INVALID_TRANSITION")
    sent = decide(
        db_client, cid, "edit_approve", version=version,
        actor=seed.TEACHER_OTHER, edited_content={"text": "[TEST] 새 담당이 직접 작성한 답장"},
    )
    assert sent.status_code == 200, sent.text
    assert _open_holds(seeded_db, key) == []


def test_reassign_h6_keeps_hold_and_uncertain_risk(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db, "complaint")
    with seeded_db.begin() as conn:
        intake.reclassify_risk(conn, ORG, rid, "uncertain", None)
        store.add_hold(conn, ORG, key, Hold(HoldCode.RISK, "[TEST] 판단 필요"))

    res = _reassign(db_client, cid)
    assert res.status_code == 200, res.text
    assert _open_holds(seeded_db, key) == ["H6"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT risk_level FROM requests WHERE id=:id"), dict(id=rid)) == "uncertain"

    version = res.json()["card"]["version"]
    err(db_client.post(
        f"{BASE}/cards/{cid}/reclassify",
        headers=auth(seed.TEACHER),
        json=dict(version=version, risk_level="normal", reason="[TEST] 옛 담당 확인"),
    ), 403, "FORBIDDEN_ROLE")
    err(decide(db_client, cid, "edit_approve", version=version, actor=seed.TEACHER_OTHER,
               edited_content={"text": "[TEST] 재분류 전 답"}), 409, "INVALID_TRANSITION")

    reclassified = db_client.post(
        f"{BASE}/cards/{cid}/reclassify",
        headers=auth(seed.TEACHER_OTHER),
        json=dict(version=version, risk_level="normal", reason="[TEST] 일반 확인"),
    )
    assert reclassified.status_code == 200, reclassified.text
    assert _open_holds(seeded_db, key) == []


def test_reassign_h3_and_h6_keeps_both_holds(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        intake.reclassify_risk(conn, ORG, rid, "uncertain", None)
        store.add_hold(conn, ORG, key, Hold(HoldCode.RISK, "[TEST] 판단 필요"))
        store.add_hold(conn, ORG, key, Hold(HoldCode.ANSWER_GAP, "[TEST] 근거 부족"))

    res = _reassign(db_client, cid)
    assert res.status_code == 200, res.text
    assert _open_holds(seeded_db, key) == ["H3", "H6"]

    version = res.json()["card"]["version"]
    reclassified = db_client.post(
        f"{BASE}/cards/{cid}/reclassify",
        headers=auth(seed.TEACHER_OTHER),
        json=dict(version=version, risk_level="normal", reason="[TEST] 일반 확인"),
    )
    assert reclassified.status_code == 200, reclassified.text
    assert _open_holds(seeded_db, key) == ["H3"]
    err(decide(db_client, cid, "approve", version=version + 1, actor=seed.TEACHER_OTHER), 409, "INVALID_TRANSITION")
    sent = decide(
        db_client, cid, "edit_approve", version=version + 1,
        actor=seed.TEACHER_OTHER, edited_content={"text": "[TEST] 고친 답장"},
    )
    assert sent.status_code == 200, sent.text
    assert _open_holds(seeded_db, key) == []


def test_reassign_h2_allows_other_class_teacher_review_and_recheck(db_client, seeded_db):
    rid, (cid,), (key,) = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        store.add_hold(conn, ORG, key, Hold(HoldCode.TOOL_FAILURE, "[TEST] 도구 오류"))

    res = _reassign(db_client, cid)
    assert res.status_code == 200, res.text
    assert _open_holds(seeded_db, key) == ["H2"]

    listed = db_client.get(REVIEW_URL, headers=auth(seed.TEACHER_OTHER))
    assert listed.status_code == 200, listed.text
    match = [r for r in listed.json()["items"] if r["target"]["card_id"] == str(cid)]
    assert len(match) == 1
    assert "recheck" in match[0]["allowed_actions"]
    rechecked = review_decide(db_client, auth(seed.TEACHER_OTHER), match[0]["id"], "recheck", version=match[0]["version"])
    assert rechecked.status_code == 200, rechecked.text


def test_reassign_blocked_cases_return_409_with_reason(db_client, seeded_db):
    # 원장 보고 카드
    rid_urgent, (report_cid,), _ = prepare(seeded_db, "complaint", urgent=True)
    r_report = _reassign(db_client, report_cid)
    err(r_report, 409, "INVALID_TRANSITION")
    assert "원장 보고" in r_report.json()["error"]["message"]

    # 이미 끝난 카드
    rid_done, (done_cid,), _ = prepare(seeded_db, "inquiry")
    assert decide(db_client, done_cid, "approve").status_code == 200
    r_done = _reassign(db_client, done_cid)
    err(r_done, 409, "INVALID_TRANSITION")
    assert "이미 끝난" in r_done.json()["error"]["message"]

    # 규칙 제안 카드
    with seeded_db.begin() as conn:
        rule_id = conn.scalar(text("""
            INSERT INTO memory_rules (org_id,owner_id,reason_code,rule_text,rule_json,status)
            VALUES (:org,:owner,'tone','[TEST] 규칙','{}','proposed') RETURNING id
        """), dict(org=ORG, owner=seed.TEACHER))
        rule_cid = conn.scalar(text("""
            INSERT INTO cards (org_id,kind,subject_type,subject_id,assignee_id,status,draft)
            VALUES (:org,'rule_proposal','memory_rule',:rid,:owner,'pending','{"summary":"[TEST] 규칙"}'::jsonb)
            RETURNING id
        """), dict(org=ORG, rid=rule_id, owner=seed.TEACHER))
    r_rule = _reassign(db_client, rule_cid)
    err(r_rule, 409, "INVALID_TRANSITION")
    assert "규칙 제안" in r_rule.json()["error"]["message"]

    # 같은 담당
    rid_same, (same_cid,), (same_key,) = prepare(seeded_db, "inquiry")
    r_same = _reassign(db_client, same_cid, teacher=seed.TEACHER)
    err(r_same, 409, "ALREADY_DECIDED")
    assert "이미 그 선생님" in r_same.json()["error"]["message"]

    # AI가 처리 중인 배정(status='open')
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_dispatch SET status='open' WHERE org_id=:org AND id=:key"),
                     dict(org=ORG, key=same_key))
    r_open = _reassign(db_client, same_cid)
    err(r_open, 409, "INVALID_TRANSITION")
    assert "AI가" in r_open.json()["error"]["message"]
