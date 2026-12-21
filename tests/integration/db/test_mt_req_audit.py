"""[TEST] 접수부터 회신까지 실제 저장 경로를 타고 모델 전송만 대체한다."""

import json
from collections import namedtuple
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text
from app.core.pii_fields import pii_json, event_query, read_value

from agents.llm import OpenAIModel
from app.core import config, users
from app.core.errors import ApiError
from app.core.log_policy import edit_metrics, fingerprint
from app.core.request_id import active_trace_id
from app.maintenance import purge_org, purge_withdrawn
from app.mock import seed
from app.modules.documents import staff_ask
from app.modules.orchestration import entry
from app.modules.requests import agent_stub, commands, graph_agent
from tests.integration.db.test_a_decisions import decide, prepare
from tests.integration.db.test_a_reply import EVENT, QUESTION, QUOTE, upload
from tests.integration.db.test_cards import BASE, auth, create

PRIVATE = "[TEST] 은하의 비공개 사유"
REASON = PRIVATE + " 010-1234-5678 " + "가" * 120
REPLY = "[TEST] 물통을 챙겨 주세요."


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("ANSWER_GATHER", "fixed")
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.setattr("app.modules.documents.embedding.enabled", lambda: False)
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})


def submit(engine, design, body=QUESTION):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), design=design, type="inquiry",
                                 child_id=seed.CHILD, body=body, client_request_id=str(uuid4()), trace_id="test-trace")
        rid = req["id"]
        if design == "a":
            root = conn.scalar(text("SELECT id FROM agent_dispatch WHERE incident_id=:rid AND seq IS NULL"), dict(rid=rid))
    if design == "a":
        entry.run_dispatch(root)
    else:
        agent_stub.run_request(rid)
    return rid


def model(monkeypatch, proposal):
    def call(self, system, user):
        data = json.loads(user)
        if self.role == "SUPERVISOR":
            result = proposal
        elif self.role == "DOCUMENT":
            chunk = next(c for c in data["chunks"] if QUOTE in c["content"])
            result = dict(text=REPLY, evidence=[dict(chunk_id=chunk["chunk_id"], quote=QUOTE)])
        else:
            assert self.role == "CHECKER"
            issues = [dict(field=k, problem=PRIVATE) for k in [["날짜", "누락"], ["출처"], []][data["attempt"] - 1]]
            result = dict(passed=not issues, issues=issues)
        return json.dumps(result, ensure_ascii=False)

    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(OpenAIModel, "_call", call)


@pytest.mark.parametrize("design", ["a", "legacy"])
@pytest.mark.parametrize("source", ["ai", "fallback", "override"])
def test_classification_and_reason(seeded_db, monkeypatch, design, source):
    if source != "fallback":
        model(monkeypatch, dict(topic_key="fee", intent=PRIVATE, risk_level="uncertain", risk_reason=REASON))
    body = PRIVATE + (" 아이가 다쳤어요" if source == "override" else " 문의")
    rid = submit(seeded_db, design, body)
    with seeded_db.begin() as conn:
        detail = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:rid AND action='classified'"),
                             dict(rid=rid))
        sources = detail["classification_sources"]
        assert sources["topic_key"] == ("fallback" if source == "fallback" else "ai")
        assert sources["intent"] == "fallback"
        assert sources["risk_level"] == ("ai" if source == "ai" else "fallback")
        req = commands.get_request(conn, seed.ORG, rid)
        reason = fingerprint((PRIVATE + " [전화번호] " + "가" * 120)[:80]) if source == "ai" else None
        assert req["risk_reason"] == detail.get("risk_reason") == reason
        assert PRIVATE not in str((detail, req["risk_reason"])) and "010-1234" not in str(detail)
        if source == "ai":
            commands.reclassify_risk(conn, seed.ORG, rid, "normal", None)
            assert commands.get_request(conn, seed.ORG, rid)["risk_reason"] is None


@pytest.mark.parametrize("mode", ["withdrawn", "qa"])
def test_reason_expires_with_request(seeded_db, mode):
    rid = submit(seeded_db, "legacy")
    with seeded_db.begin() as conn:
        commands.save_fields(conn, seed.ORG, rid, dict(risk_level="uncertain", risk_reason=PRIVATE))
        reason = commands.get_request(conn, seed.ORG, rid)["risk_reason"]
        assert reason == fingerprint(PRIVATE) and PRIVATE not in str(reason)
        if mode == "withdrawn":
            conn.execute(text("UPDATE children SET withdrawn_at=now()-interval '366 days' WHERE id=:id"),
                         dict(id=seed.CHILD))
            purge_withdrawn.run(conn, seed.CHILD)
        else:
            assert purge_org.delete_in(conn, seed.ORG, [])["requests"] >= 1
        assert not conn.scalar(text("SELECT count(*) FROM requests WHERE id=:rid"), dict(rid=rid))


@pytest.mark.parametrize("design,level", [("a", "debug"), ("legacy", "basic")])
def test_runs_for_each_rewrite(seeded_db, monkeypatch, design, level):
    upload(f"{EVENT} {QUOTE}")
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design, log_detail=level))
    monkeypatch.setenv("ANSWER_WRITER", "graph")
    model(monkeypatch, dict(topic_key="other", risk_level="normal", intent="ask", urgency="normal"))
    rid = submit(seeded_db, design)
    with seeded_db.connect() as conn:
        runs = conn.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()
        assert [r.role for r in runs] == ["supervisor", *(["writer", "checker"] * 3)]
        # 분류는 request, 회신 초안을 쓰고 확인한 호출은 기억 합친 뒤 reply 기능으로 묶여요.
        assert all((r.feature, r.target_type, r.target_id, r.org_id, r.child_id) ==
                   ("request" if r.role == "supervisor" else "reply", "request", str(rid), seed.ORG, seed.CHILD)
                   for r in runs)
        if design == "a":
            assert {r.trace_id for r in runs} == {"test-trace"}
        for row, codes in zip(runs[2::2], [["날짜", "누락"], ["출처"], []], strict=True):
            assert row.check_issue_codes == dict.fromkeys(codes, 1)
            assert row.detail == ({"attempts": [codes]} if level == "debug" else None)
        assert all(not row.check_issue_codes for row in runs if row.role != "checker")
        assert not any(value in str(runs) for value in (PRIVATE, QUESTION, REPLY, QUOTE))
        assert read_value(conn.scalar(text("SELECT draft FROM cards WHERE request_id=:rid"), dict(rid=rid)), "cards.draft")["text"] == REPLY


def test_legacy_collaboration_preserves_sources(seeded_db, monkeypatch):
    rid = submit(seeded_db, "legacy")
    model(monkeypatch, dict(topic_key="meal", urgency=PRIVATE))
    fields = graph_agent._high_risk_request(rid)
    with seeded_db.connect() as conn:
        run = conn.execute(text("SELECT * FROM ai_runs WHERE role='supervisor'")).mappings().one()
        assert (run.feature, run.target_id, run.org_id, run.child_id) == ("request", str(rid), seed.ORG, seed.CHILD)
        assert fields["classification_sources"]["topic_key"] == "ai"
        assert fields["classification_sources"]["urgency"] == "fallback"
        assert PRIVATE not in str((run, fields))


@pytest.mark.parametrize("design", ["a", "legacy"])
@pytest.mark.parametrize("choice", ["edit_approve", "approve"])
def test_approved_reply_keeps_ai_hash(db_client, seeded_db, design, choice):
    if design == "a":
        rid, (cid,), _ = prepare(seeded_db)
    else:
        rid, cid = create(db_client, "inquiry")
    with seeded_db.connect() as conn:
        before = read_value(conn.scalar(text("SELECT draft FROM cards WHERE id=:id"), dict(id=cid)), "cards.draft")["text"]
    edits = dict(edited_content={"text": PRIVATE}) if choice == "edit_approve" else {}
    final = PRIVATE if edits else before
    assert decide(db_client, cid, choice, **edits).status_code == 200
    with seeded_db.connect() as conn:
        detail, = conn.scalars(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE card_id=:id AND action='approved'"), dict(id=cid))
        assert detail["feature"] == "reply" and detail["ai_hash"] == fingerprint(before)["sha"]
        assert detail["edit"] == edit_metrics(before, final)
        assert before not in str(detail) and PRIVATE not in str(detail)
        assert commands.messages(conn, seed.ORG, rid)[-1]["body"] == final


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_urgent_fingerprints_each_open_reply(db_client, seeded_db, design):
    if design == "a":
        rid, ids, _ = prepare(seeded_db, count=2)
    else:
        rid, cid = create(db_client, "inquiry")
        ids = [cid]
    with seeded_db.connect() as conn:
        before = [namedtuple("StoredDraft", "id version body")(r.id, r.version, r.draft.get("text")) for r in conn.execute(
            pii_json("SELECT id,version,draft FROM cards WHERE request_id=:rid", reads=("cards.draft",)), dict(rid=rid))]
    result = db_client.post(f"{BASE}/cards/{ids[0]}/reclassify", headers=auth(seed.TEACHER),
                            json=dict(version=1, risk_level="urgent", risk_category="child_safety", reason="[TEST] 확인"))
    assert result.status_code == 200, result.text
    with seeded_db.connect() as conn:
        detail = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:rid AND action='risk_reclassified'"),
                             dict(rid=rid))
        assert sorted(detail["cleared_drafts"], key=lambda r: r["card_id"]) == [
            dict(card_id=str(r.id), version=r.version, **fingerprint(r.body)) for r in sorted(before)]
        assert all(r.body not in str(detail) for r in before)
        assert not any(d.get("text") != '' for d in conn.scalars(pii_json("""SELECT draft FROM cards WHERE request_id=:rid
            AND kind='reply_draft'""", reads=("cards.draft",)), dict(rid=rid)))


@pytest.mark.parametrize("design", ["a", "legacy"])
@pytest.mark.parametrize("failed", [False, True])
def test_staff_question_events(seeded_db, monkeypatch, design, failed):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design=design))
    user = users.get_user(seed.TEACHER)

    def respond(*args):
        if failed:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE")
        return dict(answer=PRIVATE, evidence=[PRIVATE])

    monkeypatch.setattr(staff_ask, "respond", respond)
    if failed:
        with pytest.raises(ApiError, match="UPSTREAM_UNAVAILABLE"):
            staff_ask.ask(user, PRIVATE)
    else:
        assert staff_ask.ask(user, PRIVATE)["answer"] == PRIVATE
    with seeded_db.connect() as conn:
        row, = conn.execute(event_query("SELECT id,org_id,actor_id,request_id,card_id,action,jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE detail->>'tool'='staff_ask'")).mappings()
        assert row.actor_id == user.id and row.request_id is None and row.card_id is None
        assert row.action == ("tool_failed" if failed else "tool_called")
        assert PRIVATE not in str(row)
        assert {key: row.detail[key] for key in ("chars", "sha")} == fingerprint(PRIVATE)
        assert row.detail["trace_id"] == active_trace_id.get()
        if failed:
            assert row.detail["evidence_count"] == 0 and row.detail["code"] == "UPSTREAM_UNAVAILABLE"
        else:
            assert set(row.detail) == {"tool", "chars", "sha", "evidence_count", "trace_id"}
            assert row.detail["evidence_count"] == 1


def test_split_sources_ignore_untrusted_labels(seeded_db, monkeypatch):
    parts = [dict(work_type="inquiry", quote=q, topic_key=topic)
             for q, topic in [("첫 문의?", "meal"), ("둘째 문의?", PRIVATE)]]
    model(monkeypatch, dict(items=parts, intent="notice", classification_sources=dict(topic_key=PRIVATE)))
    rid = submit(seeded_db, "a", "첫 문의? 둘째 문의?")
    with seeded_db.connect() as conn:
        details = conn.scalars(event_query("""
            SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='assigned' ORDER BY id
        """), dict(id=rid)).all()
        details = [d for d in details if "flags" in d]
        assert [d["classification_sources"]["topic_key"] for d in details] == ["ai", "fallback"]
        overall = conn.scalar(event_query("SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events WHERE request_id=:id AND action='classified'"),
                              dict(id=rid))
        assert overall["classification_sources"]["intent"] == "fallback"
        assert PRIVATE not in str((overall, details)) and "첫 문의" not in str(details)


def test_legacy_followup_reason(db_client, seeded_db, monkeypatch):
    rid, cid = create(db_client, "inquiry")
    assert decide(db_client, cid).status_code == 200
    model(monkeypatch, dict(risk_level="uncertain", risk_reason=PRIVATE))
    response = db_client.post(f"{BASE}/requests/{rid}/messages", headers=auth(seed.PARENT), json={"body": PRIVATE})
    assert response.status_code == 201
    with seeded_db.connect() as conn:
        reason = commands.get_request(conn, seed.ORG, rid)["risk_reason"]
        assert reason == fingerprint(PRIVATE)
        detail = next(d for d in conn.scalars(event_query("""SELECT jsonb_build_object('detail',detail,'secure_detail',secure_detail) AS detail FROM events
            WHERE request_id=:id AND agent_name='supervisor' ORDER BY id DESC"""), dict(id=rid)) if 'risk_reason' in d)
        assert detail["classification_sources"]["risk_level"] == "ai"
        assert detail["risk_reason"] == reason and PRIVATE not in str(detail)


def test_staff_event_failure_does_not_hide_answer(seeded_db, monkeypatch, caplog):
    user = users.get_user(seed.TEACHER)
    monkeypatch.setattr(staff_ask, "respond", lambda *args: dict(answer=PRIVATE, evidence=[]))
    with seeded_db.begin() as conn:
        conn.execute(text("""ALTER TABLE events ADD CONSTRAINT test_record_failure
                          CHECK (detail->>'tool' IS DISTINCT FROM 'staff_ask') NOT VALID"""))
    try:
        assert staff_ask.ask(user, PRIVATE)["answer"] == PRIVATE
        assert "IntegrityError" in caplog.text and PRIVATE not in caplog.text
    finally:
        with seeded_db.begin() as conn:
            conn.execute(text("ALTER TABLE events DROP CONSTRAINT test_record_failure"))
