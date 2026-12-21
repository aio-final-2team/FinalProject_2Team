"""[TEST] 실제 경로 측정에서 교직원 단계와 비공개 검토 결과를 연결한다."""

from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agents.compare.registry import Scope
from agents.compare.supervisor import Event
from agents.graphs.role_tools import Toolbox
from app.core import config, consents, db, users
from app.core.errors import ApiError
from app.modules.consultations import notes, preparation
from app.modules.orchestration import entry, staff_instructions
from tools.eval_compare import env, real, score


class Rows(list):
    def mappings(self):
        return self

    def all(self):
        return self


@pytest.fixture
def stage(monkeypatch):
    teacher = SimpleNamespace(id=uuid4(), org_id=uuid4(), role="teacher", is_active=True)
    scope = Scope(str(teacher.org_id), str(uuid4()), str(teacher.id), env.START, env,
                  child_id=str(uuid4()), transcript="[TEST] 담임 대본")
    engine = SimpleNamespace(url=SimpleNamespace(host="127.0.0.1", port=55433, database="yccmp_case_test"))
    conn = Mock()
    conn.scalar.return_value = None
    conn.scalars.return_value = Rows()
    conn.execute.return_value = Rows()
    monkeypatch.setattr(db, "transaction", lambda: nullcontext(conn))
    monkeypatch.setattr(users, "get_member", lambda key: teacher if key == teacher.id else None)
    monkeypatch.setattr(consents, "require_complete", Mock())
    monkeypatch.setattr(staff_instructions, "submit", Mock(return_value=uuid4()))
    monkeypatch.setattr(entry, "run_source", Mock(return_value=True))

    def run(*jobs, design="a", optional=True, **changes):
        monkeypatch.setenv("AGENT_DESIGN", design)
        monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db", agent_design=design,
                                                        optional_features=optional))
        event = Event("step", "[TEST] 교직원 질문", triggers=jobs, version=2)
        return real._measure(None, event, replace(scope, **changes), engine, None, None)

    return run, conn, teacher, scope


@pytest.mark.parametrize("job", ["inquiry", "staff_instruction", "consult_prep", "consult_summary"])
def test_only_a_opens_staff_window(stage, job):
    run, _, teacher, scope = stage
    triggers = () if job == "staff_instruction" else (job,)
    legacy = run(*triggers, design="legacy")
    assert legacy["unavailable"] == [job] and not legacy["cards"] and not legacy["failures"]
    staff_instructions.submit.assert_not_called()
    step = run(*triggers)
    assert step["unavailable"] == [] and not step["failures"]
    user, data = staff_instructions.submit.call_args.args
    consents.require_complete.assert_called_once_with(teacher)
    assert user is teacher and str(data.classroom_id) == scope.classroom_id
    assert str(data.child_id) == scope.child_id and data.body == "[TEST] 교직원 질문"
    assert data.work_type == (job if triggers else None)
    assert ("work_type" in data.model_fields_set) == bool(triggers)
    assert data.transcript == (scope.transcript if job == "consult_summary" else None)
    entry.run_source.assert_not_called()


def test_keep_confirmed_booking_and_existing_note(stage, monkeypatch):
    run, conn, teacher, _ = stage
    booking = conn.scalar.return_value = uuid4()
    monkeypatch.setattr(preparation, "enqueue", Mock())
    assert not run("consult_prep")["unavailable"]
    preparation.enqueue.assert_called_once_with(conn, teacher.org_id, booking)
    entry.run_source.assert_called_once_with("consult_prep", booking)
    box = {"note": None}
    monkeypatch.setattr(notes, "edit", lambda *_: nullcontext(box))
    assert not run("consult_summary")["unavailable"]
    entry.run_source.assert_called_with("consult_summary", box["note"]["id"])
    assert run("consult_summary")["unavailable"] == ["consult_summary"]
    staff_instructions.submit.assert_not_called()


def test_do_not_submit_guardian_or_missing_transcript(stage):
    run, *_ = stage
    assert run("inquiry", guardian_id=str(uuid4()))["unavailable"] == ["inquiry"]
    assert run("consult_summary", transcript="")["unavailable"] == ["consult_summary"]
    staff_instructions.submit.assert_not_called()


def test_respect_staff_consent_and_summary_feature(stage):
    run, *_ = stage
    assert run("consult_summary", optional=False)["failures"] == ["ApiError"]
    consents.require_complete.side_effect = ApiError(403, "CONSENT_REQUIRED")
    assert run("inquiry", child_id=None)["failures"] == ["ApiError"]
    staff_instructions.submit.assert_not_called()


def reviews(conn, scope, *items):
    # 한 단계에 배정이 여러 개여도 같은 접수 영수증을 사용한다.
    key = staff_instructions.submit.return_value
    work, results = Rows(), {}
    for job, kind, payload in items:
        role = "reply" if job == "inquiry" else "schedule"
        work.append(SimpleNamespace(id=uuid4(), source_id=str(key), work_type=job, role=role, status="done"))
        review = SimpleNamespace(kind=kind, purpose=job, payload=payload, public_status=None, status="pending",
                                 card_id=None, request_id=None, classroom_id=scope.classroom_id, child_id=scope.child_id,
                                 draft=None, note=None, consultation=None)
        results[work[-1].id] = Rows([review])

    def execute(query, params):
        sql = str(query)
        assert "FROM card_evidence" not in sql and "FROM consultation_slots" not in sql, "공개 카드가 없는 검토안"
        if "FROM agent_reviews" in sql:
            return results[params["id"]]
        return work if "FROM agent_dispatch d" in sql else Rows()

    conn.execute.side_effect = execute
    return key


def test_private_reply_uses_payload_without_public_card_lookup(stage):
    run, conn, _, scope = stage
    payload = dict(text="[TEST] 자료", evidence_ids=[101, str(uuid4())])
    reviews(conn, scope, ("inquiry", "reply_draft", payload))
    step = run("inquiry")
    card, = step["cards"]
    assert card["request_id"] is None and card["status"] == "pending"
    assert score.final_text(card) == payload["text"]
    assert score.evidence(card["draft"]) == set(score.mask_nested(payload["evidence_ids"]))
    assert not score.merge_failed(step)


def test_no_detail_for_review_from_another_source(stage, monkeypatch):
    run, conn, _, scope = stage
    reviews(conn, scope, ("consult_prep", "director_report", dict(summary="예약 준비")))
    staff_instructions.submit.return_value = uuid4()
    monkeypatch.setattr(staff_instructions, "memo", Mock())
    card, = run("consult_prep")["cards"]
    assert score.final_text(card) == "예약 준비"
    staff_instructions.memo.assert_not_called()


def test_summary_uses_teacher_detail_without_transcript(stage, monkeypatch):
    run, conn, teacher, scope = stage
    key = reviews(conn, scope, ("consult_summary", "consult_summary", {}))
    content = dict(summary="[TEST] 초안", agreed_actions=["후속"], sensitive_mentions=[dict(kind="family")])
    monkeypatch.setattr(staff_instructions, "summary", Mock(return_value=dict(status="draft", content=content)))
    card, = run("consult_summary")["cards"]
    staff_instructions.summary.assert_called_once_with(teacher, key)
    assert card["status"] == "pending" and card["draft"]["text"] == content["summary"]
    assert card["draft"]["sensitive_mentions"] == content["sensitive_mentions"]
    assert "후속" in score.final_text(card) and scope.transcript not in str(card)


def test_free_instruction_keeps_exact_slots_and_private_memo(stage, monkeypatch):
    run, conn, teacher, scope = stage
    slot = dict(start="2026-12-16T16:00:00+09:00", end="2026-12-16T16:30:00+09:00",
                room="상담실 1", room_id=str(uuid4()))
    payload = dict(text="2026-12-16 16:00 상담실 1", evidence_ids=[slot["room_id"]])
    key = reviews(conn, scope, ("consultation", "consult_slots", payload),
                  ("consult_prep", "director_report", dict(summary="관찰 1건")))
    record = dict(record_id=str(uuid4()), content="[TEST] 오늘 관찰")
    monkeypatch.setattr(preparation.records, "child_records", lambda *_: [record])

    def memo(user, source):
        assert user is teacher and source == key
        return dict(summaries=["이전 기록"], observations=[r["content"] for r in preparation.records.child_records()])

    def submit(*_):
        box = Toolbox(None, SimpleNamespace(source_kind="staff_instruction", source_id=key),
                      SimpleNamespace(work_type="consultation"), {})
        box.call("consult_slots", {})
        return key

    def candidates(box, *_):
        box.candidates = [dict(slot, teacher_id=teacher.id)]
        return box.candidates

    monkeypatch.setattr(staff_instructions, "memo", memo)
    monkeypatch.setattr(staff_instructions, "submit", submit)
    monkeypatch.setattr(Toolbox, "call", candidates)
    step = run()
    times, prep = step["cards"]
    assert times["draft"]["slots"] == [slot] and times["draft"]["text"] == payload["text"]
    assert "이전 기록" in score.final_text(prep) and record["content"] in score.final_text(prep)
    assert score.mask_nested(record["record_id"]) in score.evidence(prep["draft"])
    assert not step["failures"] and not score.merge_failed(step)


def test_private_memo_keeps_only_returned_confirmed_summary_references(stage, monkeypatch):
    run, conn, teacher, scope = stage
    key = reviews(conn, scope, ("consult_prep", "director_report", dict(summary="이전 기록")))
    confirmed, pending = uuid4(), uuid4()

    def summaries(connection, org, actor, bookings):
        assert connection is conn and org == teacher.org_id and actor == teacher.id
        return ["[TEST] 이전 확정 요약"] if confirmed in bookings else []

    def memo(user, source):
        assert user is teacher and source == key
        lines = preparation.notes.confirmed_summaries(conn, teacher.org_id, teacher.id, [confirmed, pending])
        return dict(summaries=lines, observations=[])

    monkeypatch.setattr(preparation.notes, "confirmed_summaries", summaries)
    monkeypatch.setattr(staff_instructions, "memo", memo)
    card, = run("consult_prep")["cards"]
    assert "[TEST] 이전 확정 요약" in score.final_text(card)
    assert score.evidence(card["draft"]) == {score.mask_nested(str(confirmed))}
