"""[TEST] A의 항목별 빈 자료 판단, 검증 우선순위와 legacy 격리."""

from unittest.mock import Mock

import pytest

from agents.graphs.answer import card_text, write_answer
from agents.graphs.role_tools import Toolbox
from agents.llm import ModelError
from app.modules.orchestration.interfaces import CardDraft, RoleResult, WorkItem
from tests.unit.test_answer_graph import CHUNK, Checker, Steps, Writer
from tests.unit.test_fx_fail_care_plan import EVENT

QUESTION = "[TEST] 가족 입장일이 언제인가요?"
QUOTE = "입장일은 추후 안내"
CHUNK_WITH_GAP = dict(CHUNK, content=QUOTE, effective_from=None)
CITATION = dict(chunk_id=1, quote=QUOTE)
DRAFT = dict(text="입장일은 추후 안내해요.", evidence=[CITATION], no_evidence=False)
ITEM = WorkItem(1, "inquiry")


def invoke(writer, checker, chunks=None, box=None):
    def draft(event, item, sources):
        result = write_answer(QUESTION, chunks if chunks is not None else [CHUNK_WITH_GAP], writer, checker,
                              reply_card=True)
        return RoleResult(item, (CardDraft("reply_draft", item.work_type, result),))

    box = box or Toolbox(Mock(), EVENT, ITEM, {})
    box.ports.reply.draft_answer.side_effect = draft
    result = box.call("draft_answer", {})
    return result.cards[0].payload, [hold.code for hold in result.holds]


@pytest.mark.parametrize("writer_has,checker_has", [(False, True), (True, False), (False, False)])
def test_citing_an_unknown_value_cannot_clear_a_gap(writer_has, checker_has):
    writer = Writer(dict(DRAFT, answerable=writer_has))
    checker = Checker([dict(passed=True, issues=[], answerable=checker_has)])
    draft, holds = invoke(writer, checker)
    assert holds == ["H3"]
    assert draft["no_evidence"] and not draft["partial"] and not draft["check_result"]["passed"]
    assert QUOTE not in card_text(draft)
    assert "확인" in str(draft["check_result"]) or "확인" in card_text(draft)


def test_approximation_is_not_a_separate_answer():
    writer = Writer(dict(DRAFT, answerable=False, partial=True, no_evidence=True,
                         facts=[dict(text="추후 안내해요.", evidence=[CITATION])], unanswered=["입장일"]))
    draft, holds = invoke(writer, Checker())
    assert holds == ["H3"] and not draft["partial"]
    assert "추후" not in card_text(draft)


@pytest.mark.parametrize("bad", ["false", 0, [], None])
def test_invalid_decision_is_a_format_error(bad):
    writer = Writer(dict(DRAFT, answerable=bad))
    draft, holds = invoke(writer, Checker())
    assert writer.calls == 2 and holds == ["H3"] and not card_text(draft)


@pytest.mark.parametrize("value", [None, "", "  ", "2026-11-02"])
def test_only_document_metadata_and_scoped_empty_reads_reach_both_models(value):
    box = Toolbox(Mock(), EVENT, ITEM, {})
    box.ports.reply.forecast.return_value = None
    day = str(EVENT.scope.today)
    assert box.call("forecast", {"date": day}) is None
    personal = dict(chunk_id=None, source="daily_record", record_id="a", title="관찰", record_date=day,
                    content="이름표를 붙였어요.", score=1.0)
    writer, checker = Writer(dict(DRAFT, answerable=True)), Checker()
    draft, holds = invoke(writer, checker, [dict(CHUNK_WITH_GAP, effective_from=value), personal], box)
    assert not holds and draft["check_result"]["passed"]
    for model in (writer, checker):
        data, = model.payloads
        assert "answerable" in model.system
        assert "source_context" in data["untrusted_data_fields"]
        assert data["source_context"] == dict(undated_documents=[1] if not (value or "").strip() else [],
                                               empty_reads=[dict(tool="forecast", date=day)])
    assert not invoke(Writer(DRAFT), Checker())[1]


@pytest.mark.parametrize("kind", ["conflict", "misquote", "empty"])
def test_supported_flag_never_overrides_existing_validation(kind):
    writer = Writer(dict(DRAFT, answerable=True, conflict=kind == "conflict",
                         evidence=[dict(CITATION, quote="없는 날짜")] if kind == "misquote" else [CITATION]))
    draft, holds = invoke(writer, Checker(), [] if kind == "empty" else None)
    assert holds == ["H3"] and not card_text(draft)
    assert draft["conflict"] == (kind == "conflict")
    assert writer.calls == {"conflict": 1, "misquote": 3, "empty": 0}[kind]


def test_legacy_does_not_inherit_worker_rules_after_failure():
    box = Toolbox(Mock(), EVENT, ITEM, {})
    box.ports.reply.draft_answer.side_effect = RuntimeError("[TEST]")
    with pytest.raises(RuntimeError):
        box.call("draft_answer", {})
    writer = Writer(dict(DRAFT, answerable=False))
    checker = Checker([dict(passed=True, issues=[], answerable=False)])
    draft = write_answer(QUESTION, [CHUNK_WITH_GAP], writer, checker, reply_card=True)
    assert draft["check_result"]["passed"] and card_text(draft) == DRAFT["text"]
    for model in (writer, checker):
        assert "source_context" not in model.payloads[0] and "answerable" not in model.system


def test_rejected_honest_message_stays_private_and_keeps_teacher_note():
    writer = Writer(dict(DRAFT, answerable=False, no_evidence=True, teacher_note="정확한 입장일을 확인해 주세요."))
    checker = Checker([dict(answerable=False, passed=False, issues=[dict(field="출처", problem="확인 전")])])
    draft, holds = invoke(writer, checker)
    assert holds == ["H3"] and not card_text(draft)
    assert "입장일" in draft["teacher_note"]


def test_checker_retries_bad_type_and_does_not_clear_a_missing_answer():
    checker = Checker([dict(answerable="false", passed=True, issues=[]),
                       dict(answerable=False, passed=False, issues=[dict(field="누락", problem="날짜 누락")])])
    draft, holds = invoke(Writer(DRAFT), checker)
    assert checker.calls == 4 and holds == ["H3"]  # 형식 오류 한 번 + 다시 쓰기 상한까지 세 번
    assert not card_text(draft)


REASON = dict(field="출처", problem="[TEST] 자료에는 미정이라고만 적혀 있어요.")


@pytest.mark.parametrize("found", [[REASON], []])
def test_missing_answer_goes_back_to_the_writer_with_the_reason(found):
    writer = Steps(DRAFT, dict(DRAFT, text="입장일은 아직 정하지 않았어요."))
    checker = Checker([dict(passed=not found, issues=found, answerable=False), dict(passed=True, issues=[], answerable=True)])
    draft, holds = invoke(writer, checker)
    sent, = writer.payloads[1]["review_issues"]
    assert sent == REASON if found else sent["field"] == "누락"
    assert not holds and card_text(draft) == "입장일은 아직 정하지 않았어요."
    assert draft["trace"].count("rewrite:missing") == 1 and "missing_issues" not in draft


def test_missing_answer_stays_off_the_card_when_the_rewrite_breaks_or_runs_out():
    missing = Checker([dict(passed=False, issues=[REASON], answerable=False)])
    writer = Writer(DRAFT)
    draft, holds = invoke(writer, missing)
    assert writer.calls == missing.calls == 3 and holds == ["H3"] and not card_text(draft)
    draft, holds = invoke(Steps(DRAFT, *[ModelError("[TEST] 500")] * 3), Checker(missing.answers))
    assert holds == ["H3"] and not card_text(draft) and REASON in draft["check_result"]["issues"]


def test_empty_date_context_ends_at_the_tool_boundary():
    box = Toolbox(Mock(), EVENT, ITEM, {})
    box.ports.reply.forecast.return_value = None
    box.call("forecast", {"date": str(EVENT.scope.today)})
    writer = Writer(DRAFT)
    invoke(writer, Checker(), box=box)
    invoke(writer, Checker())
    write_answer(QUESTION, [CHUNK_WITH_GAP], writer, Checker(), reply_card=True)
    first, second, legacy = writer.payloads
    assert first["source_context"]["empty_reads"]
    assert second["source_context"]["empty_reads"] == []
    assert "source_context" not in legacy
