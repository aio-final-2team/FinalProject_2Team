"""[TEST] 한 글 안에서 따로 부탁한 상담은 하나도 잃지 않고, 이어 쓴 글이 같은 상담의 때를 알리면 한 번만 제안한다."""

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from app.modules.requests.supervisor import Dialogue
from tests.unit.test_a_dispatch import EVENT, p as p, run


TOMORROW = EVENT.scope.today + timedelta(days=1)
LATER = TOMORROW + timedelta(days=2)


def talk(*texts):
    """아직 답하지 않은 보호자 글들이에요. 상담 요청은 이 글들을 모두 다시 읽어요."""
    return Dialogue([dict(id=i, body=text) for i, text in enumerate(texts, 1)], reread=True)


def offers(p):
    """찾은 상담 수, 보호자에게 보일 시간 카드 수, 담임에게 남은 검토 수예요."""
    return p.schedule.consult_slots.call_count, p.cards.save_card.call_count, p.cards.save_review.call_count


@pytest.mark.parametrize("first,second", [
    ("오늘 15시에 상담 신청합니다.", "겹치면 오늘 오후 다른 시간을 알려 주세요."),
    ("상담 신청합니다.", "가능한 시간은요?"),
    ("내일 오후 상담이요.", "내일 오후 부탁드려요."),
    ("내일 오전에 만나요.", "모레 오전 상담도 잡아 주세요."),
    (f"{TOMORROW} 오전 상담요.", f"{TOMORROW} 오후 상담도요."),
    (f"{TOMORROW.month}월 {TOMORROW.day}일 상담요.", f"{LATER.month}월 {LATER.day}일 상담도요."),
    ("월요일에 상담요.", "금요일에 다시 신청합니다."),
    ("내일 14시 상담요.", "내일 16시에도 가능해요."),
])
def test_condition_boundaries(p, first, second):
    """한 글 안에서 AI가 나눈 상담은 늘 따로 찾아요. 시간 카드는 첫 상담만 만들고 둘째는 이어 갈 검토로 남겨요.

    이 시험의 AI 대역은 다음 글을 같은 상담의 변경(continues=true)으로 정해요."""
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote=q, continues=i > 0) for i, q in enumerate((first, second))])
    run(p, "consultation", f"{first} {second}", supervisor=supervisor)
    assert offers(p) == (2, 1, 2)
    p.schedule.consult_slots.reset_mock()
    p.cards.save_card.reset_mock()
    run(p, "consultation", talk(first, second), supervisor=supervisor)
    assert p.schedule.consult_slots.call_count == p.cards.save_card.call_count == 1


@pytest.mark.parametrize("texts,cards", [
    (("낮잠 문제로 상담하고 싶어요. 아빠도 따로 통화 상담 원해요.",), 2),
    (("낮잠 문제로 상담하고 싶어요.", "내일 오후요. 아빠도 따로 통화 상담 원해요."), 2),
    (("낮잠 문제로 상담하고 싶어요. 아빠도 따로 통화 상담 원해요.", "내일 오후요."), 2),
    (("낮잠 문제로 상담하고 싶어요.", "내일 오후요."), 1),
], ids=["one-message", "time-then-another", "two-then-time", "time-only"])
def test_separate_consultations_without_a_time_are_not_folded(p, texts, cards):
    """때를 말하지 않은 상담도 따로 부탁했으면 따로 남아요. 뒤에 알린 때는 바로 앞 상담에 이어요."""
    quotes = [q for text in texts for q in text.replace("요. ", "요.|").split("|")]
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[
        dict(work_type="consultation", quote=q, slot_quote="내일 오후" if "내일" in q else None,
             continues=q == "내일 오후요.") for q in quotes])
    run(p, "consultation", talk(*texts), supervisor=supervisor)
    assert offers(p) == (cards, 1, cards)


@pytest.mark.parametrize("repeat", [True, False])
def test_model_calls_use_validated_dates(p, repeat):
    supervisor, worker = Mock(), Mock()
    pieces = ["면담해요.", "언제가 좋을까요?"]
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote=q) for q in pieces])
    days = [EVENT.scope.today + timedelta(days=n) for n in (1, 1 if repeat else 2)]

    def action(system, user):
        data = json.loads(user)
        if not data["history"]:
            return dict(tool="consult_slots", args={"date": str(days[pieces.index(data["body"])])})
        return dict(tool="write_card", args={"kind": "consult_slots", "payload": {}})

    worker.json.side_effect = action
    run(p, "consultation", " ".join(pieces), supervisor=supervisor, workers={"schedule": worker})
    assert [c.args[-2] for c in p.schedule.consult_slots.call_args_list] == days
    assert offers(p) == (2, 1, 2)


@pytest.mark.parametrize("stop", ["uncertain", "urgent", "denied"])
def test_risk_is_not_folded_into_an_ordinary_offer(p, stop):
    supervisor = Mock()
    flags = dict(out_of_scope_kind="other_teacher") if stop == "denied" else dict(risk_level=stop)
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote="면담해요."),
                                               dict(work_type="consultation", quote="시간요.", **flags)])
    results = run(p, "consultation", "면담해요. 시간요.", supervisor=supervisor)
    if stop == "urgent":
        assert len(results) == 1 and results[0].reports and not p.schedule.consult_slots.called
    else:
        assert results[0].cards and not results[0].holds
        assert results[1].holds[0].code == ("H7" if stop == "denied" else "H6")
        assert bool(results[1].cards) == (stop == "uncertain")


def test_distinct_days_are_sent_to_the_owner_in_order(p):
    parts = ["내일 면담을 신청합니다.", "모레도 별도로 신청해요."]
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote=q) for q in parts])
    run(p, "consultation", " ".join(parts), supervisor=supervisor)
    assert [c.args[-2] for c in p.schedule.consult_slots.call_args_list] == [
        EVENT.scope.today + timedelta(days=n) for n in (1, 2)]


@pytest.mark.parametrize("followed", [True, False], ids=["next-message", "one-message"])
def test_repeated_consultation_on_both_sides_of_an_inquiry(p, followed):
    consult = "상담을 신청해요."
    question = "준비물은요?"
    parts = [dict(work_type="consultation", quote=consult), dict(work_type="inquiry", quote=question),
             dict(work_type="consultation", quote=consult, continues=True)]
    supervisor = Mock()
    supervisor.json.return_value = dict(items=parts)
    body = talk(consult, f"{question} {consult}") if followed else f"{consult} {question} {consult}"
    run(p, "consultation", body, supervisor=supervisor)
    assert (p.schedule.consult_slots.call_count, p.cards.save_card.call_count) == (1 if followed else 2, 1)
    assert p.reply.draft_answer.call_count == 1
    assert p.reply.draft_answer.call_args.args[1].evidence_span == (len(consult) + 1, len(consult) + 1 + len(question))


def test_context_time_is_not_a_consultation_preference(p):
    context = "오늘 4시에 할아버지가 데리러 갑니다."
    meeting = "내일 면담할 수 있을까요?"
    supervisor = Mock()
    parts = [dict(work_type="consultation", quote=context, slot_quote=None),
             dict(work_type="consultation", quote=meeting, slot_quote="내일", continues=True)]
    supervisor.json.return_value = dict(items=parts)
    run(p, "consultation", talk(context, meeting), supervisor=supervisor)
    assert [c.args[-2] for c in p.schedule.consult_slots.call_args_list] == [TOMORROW]
    assert "slot_quote" in supervisor.json.call_args.args[0]


@pytest.mark.parametrize("first,second,quotes,wanted", [
    ("화요일 3시에 상담 되나요?", "아니다 수요일로 할게요", ("화요일 3시", "수요일"), "화요일 3시에 상담 되나요? 아니다 수요일로 할게요"),
    ("면담 부탁드려요", "화요일 2시요", (None, "화요일 2시"), "화요일 2시"),
    ("다음 주쯤 상담하고 싶어요", "네 감사합니다", ("다음 주쯤", None), "다음 주쯤 상담하고 싶어요 네 감사합니다"),
])
def test_a_time_changed_in_the_next_message_is_read_with_the_words_that_changed_it(p, first, second, quotes, wanted):
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[
        dict(work_type="consultation", quote=first, slot_quote=quotes[0]),
        dict(work_type="consultation", quote=second, slot_quote=quotes[1], continues=True)])
    run(p, "consultation", talk(first, second), supervisor=supervisor)
    assert [c.args[4] for c in p.schedule.read_wish.call_args_list] == [wanted]


@pytest.mark.parametrize("bad", ["없는 인용", " ", ["내일"], True])
def test_invalid_time_quote_does_not_hide_a_separate_request(p, bad):
    supervisor = Mock()
    parts = [dict(work_type="consultation", quote="내일 오전 상담이요.", slot_quote=None),
             dict(work_type="consultation", quote="모레 오전에도 신청합니다.", slot_quote=bad)]
    supervisor.json.return_value = dict(items=parts)
    run(p, "consultation", " ".join(q["quote"] for q in parts), supervisor=supervisor)
    assert p.schedule.consult_slots.call_count == 2


@pytest.mark.parametrize("first,second,quotes", [
    ("내일 16시 이후 상담이요.", "내일 14시 이전에도 신청해요.", (None, None)),
    ("내일 오전 면담해요.", "내일 오후 따로 만나요.", ("내일 오전", "내일 오후")),
    ("내일 14시쯤 면담해요.", "내일 16시에도 만나요.", ("내일 14시", "내일 16시")),
])
def test_disjoint_times_survive_even_if_the_quoted_day_matches(p, first, second, quotes):
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote=body, slot_quote=quote)
                                               for body, quote in zip((first, second), quotes, strict=True)])
    run(p, "consultation", f"{first} {second}", supervisor=supervisor)
    assert p.schedule.consult_slots.call_count == 2


def test_non_adjacent_conditions_do_not_steal_followup_sequence(p):
    supervisor, reply = Mock(), Mock()
    parts = [dict(work_type="consultation", quote="면담이요."),
             dict(work_type="consultation", quote="시간은요?", continues=True),
             dict(work_type="inquiry", quote="식단은요?")]
    supervisor.json.return_value = dict(items=parts)
    reply.json.return_value = dict(tool="draft_answer")
    results = run(p, "consultation", talk("면담이요.", "시간은요? 식단은요?"), supervisor=supervisor, workers={"reply": reply})
    assert [(r.item.seq, r.item.work_type) for r in results] == [(1, "consultation"), (3, "inquiry")]
    assert p.reply.draft_answer.call_args.args[1].evidence_span == (len("면담이요. 시간은요? "), len("면담이요. 시간은요? 식단은요?"))


def test_worker_reuses_the_same_day_for_a_following_time_question(p):
    supervisor, worker = Mock(), Mock()
    pieces = ["내일 오후에 상담 신청해요.", "몇 시가 좋을까요?"]
    supervisor.json.return_value = dict(items=[dict(work_type="consultation", quote=q, continues=i > 0) for i, q in enumerate(pieces)])

    def action(system, user):
        if not json.loads(user)["history"]:
            return dict(tool="consult_slots", args={"date": str(TOMORROW)})
        return dict(tool="write_card", args={"kind": "consult_slots", "payload": {}})

    worker.json.side_effect = action
    run(p, "consultation", talk(*pieces), supervisor=supervisor, workers={"schedule": worker})
    assert p.schedule.consult_slots.call_count == p.cards.save_card.call_count == 1
