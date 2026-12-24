"""[TEST] A의 항목 문맥은 해당 배정 실행 안에서만 작성기와 검사기에 전달한다."""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from agents.ask import About, Door
from agents.graphs.answer import write_answer
from agents.graphs.dispatch import dispatch
from app.modules.orchestration.interfaces import CardDraft, Claim, RoleResult
from app.modules.requests.supervisor import safe_body
from tests.unit.test_answer_graph import CHUNK, Checker, Writer
from tests.unit.test_fx_fail_care_plan import EVENT, RID, ports as ports

QUESTION = "[TEST] 겨울방학은 언제인가요?"
NEXT = "시작하는 날은요?"
ANSWER = dict(text="12월 24일부터예요.", evidence=[dict(chunk_id=1, quote="12월 24일")])


def run(ports, *pieces):
    model = Mock()
    model.json.return_value = dict(child_info=None, items=[dict(quote=safe_body(q), work_type=kind, child_info=None)
                                                           for q, kind in pieces])
    return dispatch(EVENT, ports, Claim(RID, 1), lease_until=None, supervisor=model, parallel=False,
                    body=" ".join(q for q, _ in pieces))


@pytest.mark.parametrize("barrier", [None, "consultation", "other_family"])
def test_context_is_local_and_restored_on_error(ports, barrier):
    conn = Mock()
    conn.execute.return_value.all.return_value = []
    ports.transaction.side_effect = lambda: nullcontext(conn)
    writer, checker = Writer(ANSWER), Checker()
    parts = [(QUESTION, "inquiry")]
    if barrier:
        parts.append(("다른 아이 주소?" if barrier == "other_family" else "면담해요.",
                      "inquiry" if barrier == "other_family" else barrier))
    parts.append((NEXT, "inquiry"))

    def draft(event, item, rows):
        write_answer(parts[item.seq - 1][0], [CHUNK], writer, checker, reply_card=True)
        if item.seq == len(parts):
            raise RuntimeError("[TEST]")
        return RoleResult(item, (CardDraft("reply_draft", "inquiry", {}),))

    ports.reply.draft_answer.side_effect = draft
    ports.schedule.consult_slots.return_value = []
    results = run(ports, *parts)
    assert results[-1].holds[0].code == "H2"
    write_answer(NEXT, [CHUNK], writer, checker, reply_card=True)
    for model in (writer, checker):
        assert len(model.payloads) == 3
        assert (QUESTION in model.payloads[1].get("related_questions", [])) == (barrier is None)
        assert "related_questions" not in model.payloads[2]


def test_sibling_names_and_phone_are_masked_before_use(ports):
    conn = Mock()
    conn.execute.return_value.all.return_value = [("참새", False)]
    ports.transaction.side_effect = lambda: nullcontext(conn)
    writer = Writer(ANSWER)

    def draft(event, item, rows):
        if item.seq == 2:
            # 실제 reply_service처럼 모델 호출 경계를 적용한 서비스 대역이에요.
            write_answer(NEXT, [CHUNK], Door("답 쓰기", About(["참새"]), model=writer),
                         Door("답 쓰기", About(["참새"]), model=Checker()), reply_card=True)
        return RoleResult(item, (CardDraft("reply_draft", "inquiry", {}),))

    ports.reply.draft_answer.side_effect = draft
    run(ports, ("참새와 겨울방학에 만나요. 010-1234-5678", "inquiry"), (NEXT, "inquiry"))
    context, = writer.payloads[0]["related_questions"]
    assert "겨울방학" in context and "참새" not in context and "1234" not in context


@pytest.mark.parametrize("case", ["checked", "unchecked", "topic", "timeout", "held", "other_child"])
def test_only_verified_public_paragraphs_share_a_card(ports, case):
    from uuid import uuid4

    from app.modules.orchestration.interfaces import Hold, HoldCode

    conn = Mock()
    conn.execute.return_value.all.return_value = []
    conn.begin_nested.side_effect = nullcontext
    ports.transaction.side_effect = lambda: nullcontext(conn)
    ports.reply.documents.return_value = [CHUNK]

    def draft(event, item, rows):
        second = item.seq == 2
        passed = not (second and case == "unchecked")
        child = uuid4() if second and case == "other_child" else event.scope.child_id
        if second and case == "timeout":
            return RoleResult(item, (CardDraft("reply_draft", "manual", {}),))
        data = dict(ANSWER, check_result=dict(passed=passed, attempt=item.seq), check_attempts=item.seq - 1,
                    teacher_note=str(item.seq))
        holds = (Hold(HoldCode.HUMAN_ONLY, "[TEST]"),) if second and case == "held" else ()
        return RoleResult(item, (CardDraft("reply_draft", "inquiry", data, child),), holds=holds)

    ports.reply.draft_answer.side_effect = draft
    run(ports, (QUESTION, "inquiry"), ("급식은요?" if case == "topic" else NEXT, "inquiry"))
    assert ports.store.complete.call_count == ports.cards.save_review.call_count == 2
    assert ports.cards.save_card.call_count == (1 if case == "checked" else 2)
    if case == "checked":
        payload = ports.cards.save_card.call_args.args[-1].payload
        assert payload["teacher_note"] == "1\n2" and payload["check_attempts"] == 1
        assert payload["check_result"]["attempt"] == 2 and payload["evidence"] == ANSWER["evidence"]
