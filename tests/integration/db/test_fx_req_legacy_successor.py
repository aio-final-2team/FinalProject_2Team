"""[TEST] 배포를 사이에 둔 반려 거래와 승인 그래프 재개를 실제 체크포인트로 확인한다."""

from dataclasses import replace
from uuid import UUID

import pytest
from psycopg.conninfo import make_conninfo
from sqlalchemy import text

from app.core import config
from app.mock import seed
from app.modules.requests import agent_stub, commands, graph_agent
from tests.integration.db.test_a_decisions import decide
from tests.integration.db.test_request_graph_t29 import card_for, graph_request


@pytest.fixture
def checkpoints(seeded_db, monkeypatch):
    uri = make_conninfo(graph_agent._database_uri(), options="-c search_path=fx_req_checkpoints")
    monkeypatch.setattr(graph_agent, "_database_uri", lambda: uri)
    with seeded_db.begin() as conn:
        conn.execute(text("CREATE SCHEMA fx_req_checkpoints"))
    try:
        yield
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text("DROP SCHEMA fx_req_checkpoints CASCADE"))


def reject_before_resume(client, engine, monkeypatch):
    rid, _ = graph_request(client, monkeypatch)
    old = card_for(engine, rid, "reply_draft")
    assert old["graph_thread_id"] == graph_agent.thread_id(rid)
    with monkeypatch.context() as paused:
        paused.setattr(graph_agent, "try_resume", lambda _: None)
        rejected = decide(client, old["id"], "reject", reason_code="wrong_fact")
    assert rejected.status_code == 200, rejected.text
    new = UUID(rejected.json()["next_card_id"])
    assert graph_agent.run_request(rid)["card_id"] == str(old["id"])
    return rid, old, new


def remove_markers(conn, new):
    # 반려 커밋 뒤 옛 형식으로 바꿔, 이력 행을 다시 저장해도 연결되는지 확인한다.
    assert conn.execute(text("UPDATE cards SET graph_thread_id=NULL WHERE id=:id"), dict(id=new)).rowcount == 1
    assert conn.execute(text("""
        UPDATE events SET detail=detail-'replaces' WHERE card_id=:id AND action='created' AND detail ? 'replaces'
    """), dict(id=new)).rowcount == 1


@pytest.mark.parametrize("old_format", [True, False], ids=["predeploy", "current"])
def test_legacy_rejection_resumes_only_its_successor(db_client, seeded_db, monkeypatch, checkpoints, old_format):
    rid, old, new = reject_before_resume(db_client, seeded_db, monkeypatch)
    with seeded_db.begin() as conn:
        if old_format:
            remove_markers(conn, new)
        req = commands.get_request(conn, seed.ORG, rid)
        other = agent_stub.new_card(conn, req, "reply_draft", seed.TEACHER, {"text": "[TEST] 별개 회신"})
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    graph_agent.sweep_approval_resumes()
    graph_agent.sweep_approval_resumes()
    with seeded_db.connect() as conn:
        threads = dict(conn.execute(text("SELECT id,graph_thread_id FROM cards WHERE request_id=:id"),
                                    dict(id=rid)).all())
        assert threads[new] == old["graph_thread_id"]
        assert threads[other["id"]] is None and len(threads) == 3
        assert len(commands.messages(conn, seed.ORG, rid)) == 1
    state = graph_agent.run_request(rid)
    assert (state["card_id"], state["outcome"]) == (str(new), "pending")
    assert decide(db_client, new).status_code == 409
    answer = "[TEST] 직접 작성한 회신"
    approved = decide(db_client, new, "edit_approve", edited_content={"text": answer})
    assert approved.status_code == 200, approved.text
    assert graph_agent.run_request(rid)["outcome"] == "done"
    assert graph_agent.resume_request(old["id"]) is None
    with seeded_db.connect() as conn:
        assert [m["body"] for m in commands.messages(conn, seed.ORG, rid)][1:] == [answer]
        assert conn.scalars(text("""
            SELECT decision FROM approvals WHERE card_id IN (:old,:new) ORDER BY id
        """), dict(old=old["id"], new=new)).all() == ["reject", "edit_approve"]


@pytest.mark.parametrize("missing", ["approval", "drafted", "time", "foreign_thread"])
def test_unproven_legacy_successor_is_not_linked(db_client, seeded_db, monkeypatch, checkpoints, missing):
    rid, old, new = reject_before_resume(db_client, seeded_db, monkeypatch)
    with seeded_db.begin() as conn:
        remove_markers(conn, new)
        if missing == "approval":
            conn.execute(text("DELETE FROM approvals WHERE card_id=:id"), dict(id=old["id"]))
        elif missing == "drafted":
            conn.execute(text("DELETE FROM events WHERE card_id=:id AND action='drafted'"), dict(id=new))
        elif missing == "time":
            conn.execute(text("""
                UPDATE events SET created_at=created_at+interval '1 second' WHERE card_id=:id
            """), dict(id=new))
        else:
            conn.execute(text("UPDATE cards SET graph_thread_id='other' WHERE id=:id"), dict(id=new))
    graph_agent.resume_request(old["id"])
    card = card_for(seeded_db, rid, "reply_draft")
    assert card["id"] == new
    assert card["graph_thread_id"] == ("other" if missing == "foreign_thread" else None)
    assert graph_agent.run_request(rid)["card_id"] == str(old["id"])


def test_retry_after_link_commit_keeps_waiting_for_the_same_reply(db_client, seeded_db, monkeypatch, checkpoints):
    rid, old, new = reject_before_resume(db_client, seeded_db, monkeypatch)
    with seeded_db.begin() as conn:
        remove_markers(conn, new)

    def unavailable(*args, **kwargs):
        raise RuntimeError("[TEST] 체크포인트 전달 중단")

    with monkeypatch.context() as paused:
        paused.setattr(graph_agent, "_invoke", unavailable)
        with pytest.raises(RuntimeError, match="체크포인트 전달 중단"):
            graph_agent.resume_request(old["id"])
    assert card_for(seeded_db, rid, "reply_draft")["graph_thread_id"] == old["graph_thread_id"]
    assert graph_agent.run_request(rid)["card_id"] == str(old["id"])
    graph_agent.sweep_approval_resumes()
    assert graph_agent.run_request(rid)["card_id"] == str(new)
    with seeded_db.connect() as conn:
        assert len(commands.messages(conn, seed.ORG, rid)) == 1
        assert not conn.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:id"), dict(id=new))
