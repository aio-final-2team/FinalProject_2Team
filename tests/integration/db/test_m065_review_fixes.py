"""[TEST] M065 검토 지적(4·9번) 회귀·재현 시험."""

from unittest.mock import Mock

import anyio
import pytest
from sqlalchemy import text

from app.mock import seed
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import Hold, HoldCode, WorkItem
from tests.integration.api.helpers import err
from tests.integration.api.test_a_review_api import URL, decide as review
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_a_reply import QUESTION, QUOTE, model
from tests.integration.db.test_a_sources import EVENT, upload
from tests.integration.db.test_cards import BASE, auth
from tests.integration.db.test_pr2fix_a import prepare_consultation, reassign
from tests.integration.db.test_pr2fix_int import design_a as design_a
from tests.integration.db.test_request_lock_timeout import cards_of, queued

ORG = seed.ORG


def _listed(client, actor=seed.TEACHER_OTHER):
    response = client.get(URL, headers=auth(actor))
    assert response.status_code == 200, response.text
    return {r["id"]: r for r in response.json()["items"]}


def _reassign(client, cid, teacher=seed.TEACHER_OTHER, reason="[TEST] 담당 변경"):
    return client.post(
        f"{BASE}/cards/{cid}/reassign",
        headers=auth(seed.DIRECTOR),
        json=dict(assignee_id=str(teacher), reason=reason),
    )


def test_reassigned_h3_card_recheck_fills_draft_and_releases_hold(db_client, seeded_db, monkeypatch, design_a):  # noqa: F811
    """[TEST] 4번: H3 보류 카드의 담당을 바꾼 뒤 새 담당이 recheck하면 초안이 채워지고 H3 보류가 풀린다."""
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, lambda _: dict(text="", no_evidence=True, evidence=[]))
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert not card["draft"]["text"]

    # 원장이 다른 반 교사로 담당 변경
    res = _reassign(db_client, card["id"], seed.TEACHER_OTHER)
    assert res.status_code == 200, res.text

    # agent_dispatch.teacher_id도 새 담당으로 갱신돼야 한다.
    with seeded_db.connect() as conn:
        dispatch_id, teacher_id = conn.execute(text("""
            SELECT d.id, d.teacher_id FROM agent_reviews r
            JOIN agent_dispatch d ON (d.org_id, d.id)=(r.org_id, r.dispatch_id)
            WHERE r.org_id=:org AND r.card_id=:cid
        """), dict(org=ORG, cid=card["id"])).one()
    assert teacher_id == seed.TEACHER_OTHER

    # 새 담당이 recheck 요청
    reviews = _listed(db_client, seed.TEACHER_OTHER)
    key = next(k for k, v in reviews.items() if v["target"]["card_id"] == str(card["id"]))
    assert review(db_client, auth(seed.TEACHER_OTHER), key, "recheck", version=reviews[key]["version"]).status_code == 200

    def write(data):
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    writer = Mock(side_effect=write)
    model(monkeypatch, writer)
    entry.run_dispatch(dispatch_id)
    writer.assert_called_once()

    saved, = cards_of(seeded_db, rid)
    assert saved["draft"]["text"] == "물통을 준비해 주세요."
    assert saved["check_result"]["passed"] is True
    with seeded_db.connect() as conn:
        open_holds = conn.scalars(text(
            "SELECT code FROM agent_holds WHERE org_id=:org AND dispatch_id=:key AND released_at IS NULL"
        ), dict(org=ORG, key=dispatch_id)).all()
        review_status = conn.scalar(text(
            "SELECT status FROM agent_reviews WHERE org_id=:org AND id=:id"
        ), dict(org=ORG, id=key))
    assert open_holds == []
    assert review_status != "on_hold"


def test_reassigned_card_recheck_succeeds_even_if_old_teacher_deactivated(db_client, seeded_db, monkeypatch, design_a):  # noqa: F811
    """[TEST] 4번: 옛 담당이 비활성화돼도 agent_dispatch.teacher_id가 새 담당이라 recheck가 실패하지 않는다."""
    upload(f"{EVENT} {QUOTE}")
    model(monkeypatch, lambda _: dict(text="", no_evidence=True, evidence=[]))
    rid, tasks = queued(QUESTION)
    anyio.run(tasks)
    card, = cards_of(seeded_db, rid)
    assert _reassign(db_client, card["id"], seed.TEACHER_OTHER).status_code == 200

    # 옛 담당 비활성화
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE users SET is_active=false WHERE id=:id"), dict(id=seed.TEACHER))
        dispatch_id = conn.scalar(text(
            "SELECT dispatch_id FROM agent_reviews WHERE org_id=:org AND card_id=:cid"
        ), dict(org=ORG, cid=card["id"]))

    reviews = _listed(db_client, seed.TEACHER_OTHER)
    key = next(k for k, v in reviews.items() if v["target"]["card_id"] == str(card["id"]))
    assert review(db_client, auth(seed.TEACHER_OTHER), key, "recheck", version=reviews[key]["version"]).status_code == 200

    def write(data):
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)
    entry.run_dispatch(dispatch_id)
    saved, = cards_of(seeded_db, rid)
    assert saved["draft"]["text"] == "물통을 준비해 주세요."


def test_reassigned_consultation_updates_dispatch_teacher_and_recheck_scope(db_client, seeded_db):
    """[TEST] 4번: 상담 카드 담당 변경 시 agent_dispatch.teacher_id도 바뀌어 새 담당 scope가 일치한다."""
    url, cid, _ = prepare_consultation(db_client, seeded_db)
    assert _reassign(db_client, cid, seed.TEACHER_OTHER).status_code == 200

    with seeded_db.connect() as conn:
        row = conn.execute(text("""
            SELECT d.* FROM agent_reviews r
            JOIN agent_dispatch d ON (d.org_id, d.id)=(r.org_id, r.dispatch_id)
            WHERE r.org_id=:org AND r.card_id=:cid LIMIT 1
        """), dict(org=ORG, cid=cid)).mappings().one()
        assert row["teacher_id"] == seed.TEACHER_OTHER
        incident = entry._incident(conn, dict(row))
        assert incident.scope.teacher_id == seed.TEACHER_OTHER
        # consult_slots 조회가 PermissionError("상담 대상 불일치") 없이 통과해야 한다.
        owners = entry.owner_ports()
        slots = owners.schedule.consult_slots(conn, ORG, incident.scope, incident.scope.today, incident.source_id, {})
        assert isinstance(slots, list)


def test_reassign_blocked_while_sibling_dispatch_is_open(db_client, seeded_db):
    """[TEST] 4번: 같은 글의 형제 배정(seq=2)이 open이면 담당 변경이 409로 막혀 담당이 갈라지지 않는다."""
    rid, (cid1, _), (key1, key2) = prepare(seeded_db, "inquiry", count=2)
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE agent_dispatch SET status='open' WHERE org_id=:org AND id=:key"),
                     dict(org=ORG, key=key2))

    res = _reassign(db_client, cid1, seed.TEACHER_OTHER)
    err(res, 409, "INVALID_TRANSITION")
    assert "AI가" in res.json()["error"]["message"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT assignee_id FROM requests WHERE id=:id"), dict(id=rid)) == seed.TEACHER


def test_reassigned_h2_card_recheck_releases_h2_and_allows_approve(db_client, seeded_db, monkeypatch, design_a):  # noqa: F811
    """[TEST] 9번: H2 보류 카드를 재배정 뒤 새 담당이 recheck해 성공하면 H2가 풀리고 답장을 보낼 수 있다."""
    upload(f"{EVENT} {QUOTE}")
    rid, (cid,), (key,) = prepare(seeded_db, "inquiry")
    with seeded_db.begin() as conn:
        store.add_hold(conn, ORG, key, Hold(HoldCode.TOOL_FAILURE, "[TEST] 도구 오류"))

    res = _reassign(db_client, cid, seed.TEACHER_OTHER)
    assert res.status_code == 200, res.text

    reviews = _listed(db_client, seed.TEACHER_OTHER)
    review_id = next(k for k, v in reviews.items() if v["target"]["card_id"] == str(cid))
    assert review(db_client, auth(seed.TEACHER_OTHER), review_id, "recheck", version=reviews[review_id]["version"]).status_code == 200

    def write(data):
        chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
        return dict(text="물통을 준비해 주세요.", evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])

    model(monkeypatch, write)
    entry.run_dispatch(key)

    with seeded_db.connect() as conn:
        open_holds = conn.scalars(text(
            "SELECT code FROM agent_holds WHERE org_id=:org AND dispatch_id=:key AND released_at IS NULL"
        ), dict(org=ORG, key=key)).all()
        dispatch_status = conn.scalar(text(
            "SELECT status FROM agent_dispatch WHERE org_id=:org AND id=:key"
        ), dict(org=ORG, key=key))
        cur_version = conn.scalar(text("SELECT version FROM cards WHERE id=:id"), dict(id=cid))
    assert open_holds == []
    assert dispatch_status == "done"

    sent = decide(db_client, cid, "approve", version=cur_version, actor=seed.TEACHER_OTHER)
    assert sent.status_code == 200, sent.text
