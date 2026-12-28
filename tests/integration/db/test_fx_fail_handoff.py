"""[TEST] 단일 유형의 A 접수에서 필요한 반대 업무만 교사에게 연결한다."""

from uuid import UUID

import pytest
from sqlalchemy import text

from app.api.schemas.agent_reviews import ReviewDecision
from app.core import users
from app.mock import seed
from app.modules.consultations import slots
from app.modules.orchestration import review_actions
from app.modules.requests import commands
from tests import fake_supervisor
from tests.integration.db.test_a_reply import model, run
from tests.integration.db.test_a_sources import ORG, upload
from tests.integration.db.test_consultations import future_day
from tests.integration.db.test_fx_fail_replies import COLOR, FIRST, cite, links, request, split


@pytest.fixture(autouse=True)
def preference(monkeypatch):
    monkeypatch.setattr(slots, "read_preference", fake_supervisor.rule_preference)


def confirm_once(engine, rid, kind, quote):
    teacher = users.get_user(seed.TEACHER)
    with engine.connect() as conn:
        row, = conn.execute(text("""
            SELECT r.id,r.version,r.card_id,d.followup_request_id,d.evidence_start,d.evidence_end
            FROM agent_dispatch d JOIN agent_reviews r ON d.id=r.dispatch_id
            WHERE d.incident_id=:id AND d.work_type=:kind
        """), dict(id=rid, kind=kind)).mappings()
        assert row.card_id is None and row.followup_request_id is None
        req = commands.get_request(conn, ORG, rid)
        assert req["type"] != kind and not conn.scalar(text("""
            SELECT 1 FROM consultation_bookings WHERE request_id=:id
        """), dict(id=rid))
        messages = commands.messages(conn, ORG, rid)
        assert len(messages) == 1 and messages[0]["body"][row.evidence_start:row.evidence_end] == quote
    visible = review_actions.listing(teacher, None, None, 1, 100)["items"]
    assert "create_followup" in next(v for v in visible if v["id"] == row.id)["allowed_actions"]
    decision = ReviewDecision(action="create_followup", version=row.version)
    linked = review_actions.decide(teacher, row.id, decision).followup_request_id
    assert UUID(review_actions.decide(teacher, row.id, decision)["followup_request_id"]) == linked
    with engine.connect() as conn:
        child = commands.get_request(conn, ORG, linked)
        assert child["type"] == kind and child["body"] == quote
        assert all(child[k] == req[k] for k in ("child_id", "requester_id", "classroom_id"))
        assert len(commands.messages(conn, ORG, rid)) == 1
        assert not conn.scalar(text("SELECT 1 FROM consultation_bookings WHERE request_id IN (:a,:b)"),
                               dict(a=rid, b=linked))


@pytest.mark.parametrize("full", [False, True])
def test_appointment_only_keeps_inquiry_and_has_no_application_guide(seeded_db, monkeypatch, full):
    day = future_day()
    body = f"[TEST] 집에서의 놀이 이야기로 {day}에 담임과 따로 만나고 싶어요."
    rid = request(seeded_db, body)
    if full:
        monkeypatch.setattr(slots, "find_consult_slots", lambda *a, **kw: [])
    calls = []
    model(monkeypatch, lambda data: calls.append(data) or dict(text="", no_evidence=True, evidence=[]))
    results = run(seeded_db, rid, split(body, handoff=dict(needed="consultation", quote=body)))
    assert [r.item.work_type for r in results] == ["inquiry", "consultation"]
    assert not calls and not results[0].cards and results[0].reports[0].needed == "consultation"
    assert not results[1].holds
    with seeded_db.connect() as conn:
        review, = links(conn, rid)
        assert commands.get_request(conn, ORG, rid)["status"] == "awaiting_review"
        assert review.kind == ("needs_info" if full else "consult_slots")
        assert not conn.scalar(text("SELECT 1 FROM cards WHERE request_id=:id"), dict(id=rid))
    confirm_once(seeded_db, rid, "consultation", body)


@pytest.mark.parametrize("origin", ["inquiry", "consultation"])
def test_missing_second_role_gets_its_own_words_only(seeded_db, monkeypatch, origin):
    appointment = f"{future_day()}에 만나고 싶습니다."
    parts = [FIRST, appointment]
    if origin == "consultation":
        parts.reverse()
    primary, extra = parts
    needed = "consultation" if origin == "inquiry" else "inquiry"
    upload(f"한뼘공방 {COLOR}")
    questions = []

    def answer(data):
        questions.append(data["question"])
        return dict(text=COLOR, evidence=[cite(data, COLOR)])

    model(monkeypatch, answer)
    rid = request(seeded_db, *parts, kind=origin)
    results = run(seeded_db, rid, split(*parts, kind=origin, handoff=dict(needed=needed, quote=extra)))
    assert [r.needed for result in results for r in result.reports] == [needed]
    assert questions == [FIRST]
    with seeded_db.connect() as conn:
        first, follow = links(conn, rid)
        assert first.card_id and follow.card_id is None
        assert {first.kind, follow.kind} == {"reply_draft", "consult_slots"}
        assert not any(r.holds for r in results)
    confirm_once(seeded_db, rid, needed, extra)
