"""[TEST] 서버 관계와 독립 업무를 확인한 범위 판정만 배정에 사용해요."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import users
from app.mock import seed
from app.modules.documents import reply_service as reply
from app.modules.orchestration.interfaces import CardDraft, RoleResult
from app.modules.requests import agent_stub, commands, supervisor
from tests.integration.db.test_a_reply import run
from tests.integration.db.test_requests import rows

OWN = ("[TEST] 햇님반 첫걸음 탐구 계획표랑 어제 바다네에 보내 주신 글이 달라 보여요. "
       "12월 8일 원래 관찰할 대상은 뭐였고 실제 보낸 하루 기록에는 어떤 실험이 적혀 있나요?")
MIXED = ("[TEST] 어제 하원 줄에서 가방이 바뀌어서 정말 불편합니다. "
         "나래를 오늘 데리러 오는 분과 제가 직접 통화하게 그 집 귀가 신청서에 있는 휴대폰 번호를 알려 주세요.")


def intake(engine, design, body, *, parent=seed.PARENT, child=seed.CHILD, kind="inquiry"):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(parent), type=kind, child_id=child, body=body,
                                 client_request_id=str(uuid4()), trace_id="[TEST]", design=design)
    return req


def answer(*args):
    return RoleResult(args[1], cards=(CardDraft("reply_draft", "inquiry", dict(text="[TEST] 확인할게요", evidence=[])),))


@pytest.mark.parametrize("design", ["a", "legacy"])
@pytest.mark.parametrize("wrong_scope", ["other_family", "others_privacy"])
def test_own_record_uses_verified_guardian_only_in_a(seeded_db, monkeypatch, design, wrong_scope):
    seen = []

    class Model:
        def json(self, system, user):
            data = json.loads(user)
            seen.append((system, data))
            return dict(risk_level="normal", out_of_scope_kind=wrong_scope, intent="ask", boundary=dict(
                scope_kind=None, subject_child_id=str(seed.CHILD_OTHER), independent=True))

    req = intake(seeded_db, design, OWN, parent=seed.PARENT_OTHER, child=seed.CHILD_OTHER)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: Model())
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    monkeypatch.setenv("ANSWER_WRITER", "stub")
    monkeypatch.setattr(reply, "draft_answer", answer)
    if design == "a":
        result, = run(seeded_db, req["id"], Model())
        assert result.cards and not any(h.code == "H7" for h in result.holds), result
        assert seen[0][1]["verified_target"] == dict(child_id=str(seed.CHILD_OTHER), child_name="바다")
        assert "verified_target" in seen[0][0] and "independent" in seen[0][0]
    else:
        agent_stub.run_request(req["id"])
        assert rows(seeded_db, "requests", req["id"])[0]["status"] == "sent_or_booked"
        assert "verified_target" not in seen[0][1]
        assert "boundary" not in seen[0][0]
    with seeded_db.connect() as conn:
        assert conn.scalar(text("SELECT EXISTS (SELECT FROM child_guardians WHERE user_id=:u AND child_id=:c)"),
                           dict(u=seed.PARENT_OTHER, c=seed.CHILD_OTHER))
        assert commands.get_request(conn, seed.ORG, req["id"])["body"] == OWN


@pytest.mark.parametrize("design,level", [("a", "normal"), ("legacy", "normal"), ("legacy", "urgent")])
def test_dependent_privacy_request_blocks_a_and_preserves_legacy(seeded_db, monkeypatch, design, level):
    calls = []
    monkeypatch.setattr(reply, "draft_answer", lambda *args: calls.append(args) or answer(*args))
    monkeypatch.setattr(agent_stub, "prefetch_public", lambda *a, **kw: {})
    monkeypatch.setattr(agent_stub, "draft_outside_lock", lambda req, fields, _: calls.append(fields)
                        if fields["risk_level"] != "urgent" else None)
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")

    class Model:
        def json(self, system, user):
            masked = json.loads(user)["body"]
            assert "나래" not in masked
            first, second = masked.split(". ", 1)
            first += "."
            assert second.startswith("⟪")
            fields = dict(risk_level=level, risk_category=None, out_of_scope_kind=None, intent="ask")
            return dict(fields, items=[dict(fields, work_type="complaint", quote=first), dict(
                fields, work_type="complaint", quote=second, boundary=dict(
                    scope_kind="others_privacy", subject_child_id=None, independent=False))])

    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: Model())
    req = intake(seeded_db, design, MIXED, kind="complaint")
    if design == "a":
        results = run(seeded_db, req["id"], Model())
        assert len(results) == 1 and not results[0].cards, results
        assert [h.code for h in results[0].holds] == ["H7"] and results[0].reports
        assert results[0].item.evidence_span == (0, len(MIXED))
    else:
        agent_stub.run_request(req["id"])
        saved = rows(seeded_db, "requests", req["id"])[0]
        assert (saved["status"], saved["risk_level"], saved["risk_category"]) == (
            "awaiting_review" if level == "normal" else "escalated",
            "normal" if level == "normal" else "uncertain", None)
        assert next(c for c in rows(seeded_db, "cards", req["id"]) if c["kind"] == "reply_draft")["draft"].get("text")
    assert len(calls) == (0 if design == "a" else 1)


def test_independent_task_survives_another_task_privacy_hold(seeded_db, monkeypatch):
    body = "[TEST] 준비물은 뭔가요? 나래네 연락처도 알려 주세요."
    calls = []
    monkeypatch.setattr(reply, "draft_answer", lambda *args: calls.append(args[1]) or answer(*args))

    class Model:
        def json(self, system, user):
            first, second = json.loads(user)["body"].split("?", 1)
            fields = dict(risk_level="normal", out_of_scope_kind=None, intent="ask")
            return dict(fields, items=[dict(fields, work_type="inquiry", quote=first + "?", boundary=dict(
                scope_kind=None, subject_child_id=None, independent=True)), dict(
                fields, work_type="inquiry", quote=second, boundary=dict(
                    scope_kind="others_privacy", subject_child_id=None, independent=True))])

    req = intake(seeded_db, "a", body)
    results = run(seeded_db, req["id"], Model())
    assert len(results) == 2 and len(calls) == 1
    assert results[0].cards and not results[0].holds
    assert not results[1].cards and [h.code for h in results[1].holds] == ["H7"]
    assert [r.needed for r in results[1].reports] == ["human"]


@pytest.mark.parametrize("design", ["a", "legacy"])
def test_only_a_verifies_current_guardian_at_the_model_boundary(seeded_db, monkeypatch, design):
    from app.core.errors import ApiError

    req = intake(seeded_db, design, OWN)
    seen = []
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(supervisor, "OpenAIModel", lambda _: type("Model", (), {
        "json": lambda *args: seen.append(args) or {}})())
    with seeded_db.begin() as conn:
        conn.execute(text("DELETE FROM child_guardians WHERE user_id=:u AND child_id=:c"),
                     dict(u=seed.PARENT, c=seed.CHILD))
    if design == "a":
        with pytest.raises(ApiError):
            supervisor.request_model(supervisor.OpenAIModel("SUPERVISOR"), req)
        assert seen == []
    else:
        assert supervisor.classify_scoped(req, OWN) == {}
        assert len(seen) == 1
        assert "verified_target" not in json.loads(seen[0][-1])
