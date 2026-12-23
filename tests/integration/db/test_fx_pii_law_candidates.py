"""[TEST] 문의 법령도 등록 원문으로 읽고 작성·검사·최종 인용을 통과해요."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.core.schedule import KST
from app.mock import seed
from app.modules.documents import ports, reply_service as reply
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem
from app.modules.requests import commands

TODAY = datetime.now(KST).date()
SCOPE = Scope(seed.ORG, seed.CLASS_STAR, seed.PARENT, TODAY,
              guardian_id=seed.PARENT, child_id=seed.CHILD, teacher_id=seed.TEACHER)
QUOTE = "학교의 장은 감염병에 걸릴 우려가 있는 학생에게 등교 중지를 명할 수 있다."
QUESTION = "[TEST] 감염병에 걸릴 우려가 있을 때 등교 중지를 명하는 주체는 누구인가요?"


@pytest.fixture
def law_scope():
    return replace(SCOPE, today=datetime.now(KST).date())


def source(kind="law"):
    return dict(doc_type=kind, document_title="[TEST] 학교보건법 제8조", location="제8조",
                content=QUOTE, source_url="https://www.law.go.kr/법령/학교보건법/제8조",
                fetched_at=datetime.now(KST).isoformat(), score=0.9)


def asked(conn, job):
    return commands.intake(conn, users.get_user(seed.PARENT), type=job, child_id=seed.CHILD, body=QUESTION,
                           client_request_id=str(uuid4()), trace_id="[TEST]", design="a")[0]


@pytest.mark.parametrize("job", ["inquiry", "complaint"])
@pytest.mark.parametrize("stored", [False, True])
def test_law_candidate_matches_final_verifier(seeded_db, job, stored, law_scope):
    with seeded_db.begin() as conn:
        law = source()
        if stored:
            ref = ports.save_public_source(conn, seed.ORG, law)
            law = dict(chunk_id=ref, content="[TEST] 전달한 본문을 신뢰하면 안 돼요", score=0.9)
        # 법령만 모았으면 원 안내문도 함께 찾는다. 법령은 등록된 원문 하나로 남는다.
        chunks = [c for c in reply._candidates(conn, law_scope, asked(conn, job), [law]) if c["content"] == QUOTE]
        assert len(chunks) == 1
        evidence = [dict(chunk_id=chunks[0]["chunk_id"], quote=QUOTE, score=0.9)]
        assert reply._verify(conn, law_scope, job, evidence) == evidence
        assert chunks[0]["chunk_id"] > 0


def test_law_reaches_writer_and_checker_then_is_revalidated(seeded_db, monkeypatch, law_scope):
    with seeded_db.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD,
                                 body=QUESTION, client_request_id=str(uuid4()), trace_id="[TEST]", design="a")
        version = commands.messages(conn, seed.ORG, req["id"])[-1]["id"]
    incident = Incident(seed.ORG, req["id"], "request", req["id"], version, "inquiry", law_scope, "[TEST]")
    seen = []

    class Model:
        def __init__(self, role):
            self.role = role

        def json(self, system, user):
            assert seeded_db.pool.checkedout() == 0
            data = json.loads(user)
            seen.append((self.role, data))
            if self.role == "CHECKER":
                assert data["evidence"][0]["quote"] == QUOTE
                return dict(passed=True, issues=[])
            law, = data["chunks"]
            assert law["content"] == QUOTE and law["chunk_id"] > 0
            return dict(text="[TEST] 학교의 장이 명할 수 있어요.",
                        evidence=[dict(chunk_id=law["chunk_id"], quote=QUOTE)])

    monkeypatch.setattr(reply, "_Model", Model)
    result = reply.draft_answer(incident, WorkItem(1, "inquiry"), [source()])
    draft, = result.cards
    assert [role for role, _ in seen] == ["DOCUMENT", "CHECKER"]
    assert draft.payload["check_result"]["passed"] and not result.holds
    evidence, = draft.payload["evidence"]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT content FROM document_chunks WHERE id=:id"),
                           dict(id=evidence["chunk_id"])) == evidence["quote"] == QUOTE
        assert [m["body"] for m in commands.messages(conn, seed.ORG, req["id"])] == [QUESTION]


def test_complaint_still_excludes_forecast(seeded_db, law_scope):
    with seeded_db.begin() as conn:
        forecast = source("public_data")
        ref = ports.save_public_source(conn, seed.ORG, forecast)
        for supplied in (forecast, dict(chunk_id=ref)):
            found = reply._candidates(conn, law_scope, asked(conn, "complaint"), [supplied])
            assert QUOTE not in [c["content"] for c in found]
        assert reply._candidates(conn, law_scope, dict(type="inquiry"), [dict(chunk_id=ref)])


@pytest.mark.parametrize("unusable", ["foreign_org", "staff", "superseded", "expired"])
def test_law_id_does_not_bypass_source_scope(seeded_db, unusable, law_scope):
    with seeded_db.begin() as conn:
        org = seed.NEIGHBORHOOD_ORG if unusable == "foreign_org" else seed.ORG
        ref = ports.save_public_source(conn, org, source())
        if unusable != "foreign_org":
            changes = {"staff": "visibility='staff'", "superseded": "status='superseded'",
                       "expired": "effective_from=NULL,effective_to=:end"}
            conn.execute(text("UPDATE documents SET " + changes[unusable] +
                              " WHERE id=(SELECT document_id FROM document_chunks WHERE id=:id)"), dict(id=ref, end=law_scope.today - timedelta(days=1)))
        assert reply._candidates(conn, law_scope, dict(type="inquiry"), [dict(chunk_id=ref)]) == []
