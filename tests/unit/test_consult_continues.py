"""[TEST] 계속 여부는 불리언 AI 값만 따르고 원래 위치와 상담 조각을 보존해요."""
from datetime import date

import pytest

from agents.graphs.role_worker import consultation_items
from app.modules.orchestration.interfaces import WorkItem


@pytest.mark.parametrize("value,number", [(True, 1), (False, 2), (None, 2), ("true", 2), (1, 2), ({}, 2)])
def test_only_boolean_true_joins_across_an_inquiry(value, number):
    texts = ["[TEST] 상담해요.", "[TEST] 일정표는요?", "[TEST] 오전으로요."]
    body = "\n".join(texts)
    spans = [(0, len(texts[0])), (len(texts[0])+1, len(texts[0])+1+len(texts[1])), (body.rindex(texts[2]), len(body))]
    items = [WorkItem(i, "inquiry" if i == 2 else "consultation", span) for i, span in enumerate(spans, 1)]
    fields = {item: dict(intent="ask", continues=value if i == 2 else False) for i, item in enumerate(items)}
    grouped, _, wanted = consultation_items(fields, body, date(2026, 12, 29), 0, [], messages=spans)
    assert len([i for i in grouped if i.work_type == "consultation"]) == number
    assert items[1] in grouped and items[0].evidence_span == spans[0]
    if value is True:
        assert list(grouped) == items[:2]
        assert grouped[items[0]]["consultation_spans"] == [spans[0], spans[2]]
        assert texts[1] not in wanted[items[0]] and texts[2] in wanted[items[0]]


def test_changed_teacher_ask_is_not_absorbed_by_the_first_consultation():
    from types import SimpleNamespace
    from app.modules.orchestration.entry import _Run
    from app.modules.requests.supervisor import Dialogue
    texts = ["[TEST] 면담을 원해요.", "[TEST] 별도 통화 부탁이요.", "[TEST] 통화는 오후로 고칠게요."]
    body = Dialogue([dict(id=i, body=t) for i, t in enumerate(texts, 1)], reread=True)
    spans = body.parent_spans
    body.asks = [dict(work_type="consultation")]
    body.kept = [("consultation", *spans[1])]
    fields = [dict(intent="ask", continues=i > 0) for i in range(3)]
    pieces = [("consultation", span, f) for span, f in zip(spans, fields)]
    proposal = dict(changed=[1], withdrawn=[], items=[dict(work_type="consultation", quote=t) for t in texts])
    run = SimpleNamespace(body=body, event=SimpleNamespace(scope=SimpleNamespace(today=date(2026, 12, 29))))
    grouped, _, _ = _Run.group_consultations(run, pieces, proposal)
    assert [span for _, span, _ in grouped] == [spans[0], spans[2]]
    assert grouped[1][2]["continues"] is False
