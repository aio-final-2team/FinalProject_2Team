"""[TEST] 인용 밖 배경 조건과 다른 항목의 읽기 예산을 섞지 않는다."""
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest

from agents.graphs.role_worker import _slot_quotes
from app.modules.orchestration.interfaces import WorkItem
from tests.unit.test_a_dispatch import EVENT, p as p, run


@pytest.mark.xfail(strict=True, reason="네온 10: 날짜만 인용해도 원문 시각을 보존하는 기존 계약과 충돌")
def test_quote_excludes_old_weekday_and_background_time():
    day = EVENT.scope.today + timedelta(days=1)
    item = WorkItem(1, "consultation", (0, 100))
    quote = f"{day} 상담해요."
    body = f"지난 화요일 4시에 데리러 갔어요. {quote}"
    pref = _slot_quotes([dict(work_type="consultation", slot_quote=quote)], {item: body}, EVENT.scope.today)[item]
    assert pref == dict(date_from=str(day), date_to=str(day))


def test_each_deterministic_item_can_finish_after_four_reads(p):
    body = " ".join(f"질문{i}?" for i in range(5))
    supervisor = Mock()
    supervisor.json.return_value = dict(items=[dict(work_type="inquiry", quote=f"질문{i}?", topic_key=str(i)) for i in range(5)])
    reads = [("documents", dict(doc_type=kind, query="[TEST]"))
             for kind in ("menu", "schedule", "notice", "policy")]
    with patch("agents.graphs.role_tools.Toolbox.reply_reads", return_value=reads), \
            patch("app.modules.documents.ports.other_child_names", return_value=[]):
        result = run(p, body=body, supervisor=supervisor, parallel=False)
    assert len(result) == 5
    assert all(r.cards and not r.reports for r in result)
    assert p.reply.draft_answer.call_count == 5
