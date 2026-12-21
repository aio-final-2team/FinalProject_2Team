"""[TEST] 자료 찾기가 한 종류만 찾더라도 원문 검색의 다른 종류 근거를 보존해요."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from agents.graphs import gather
from app.modules.documents import reply_service as reply
from app.modules.orchestration.interfaces import WorkItem


@pytest.mark.parametrize("found", [True, False, None])
def test_gather_complements_original_candidates_without_db_or_model(monkeypatch, found):
    baseline = [dict(chunk_id=n, content=f"[TEST] 원문 검색 {n}", score=1 - n / 100)
                for n in range(1, 13)]
    extra = dict(chunk_id=20, content="[TEST] 날짜로 좁힌 검색", score=1)
    selected = [baseline[0], extra] if found else found
    req = dict(type="inquiry", body="[TEST] 신청 방법", intent="ask", urgency="normal", risk_level="normal")
    event = SimpleNamespace(request_type="inquiry", scope=SimpleNamespace(), input_version=1)
    reads = []

    def candidates(conn, scope, req, sources):
        reads.append(sources)
        return selected if sources else baseline

    class Captured(Exception):
        pass

    def write(question, chunks, *args, **kwargs):
        ids = [c["chunk_id"] for c in chunks]
        assert 2 in ids  # 원문 검색에만 있던 다른 종류 근거
        assert len(ids) == len(set(ids)) <= gather.MAX_CANDIDATES
        if found:
            assert extra["chunk_id"] in ids  # 날짜를 좁혀 얻은 근거도 유지
        else:
            assert chunks == baseline
        raise Captured

    monkeypatch.setattr(reply, "transaction", lambda: nullcontext(None))
    monkeypatch.setattr(reply, "request_input", lambda *args: req.copy())
    monkeypatch.setattr(reply, "current_input", lambda *args: True)
    monkeypatch.setattr(reply.ports, "other_child_names", lambda *args: [])
    monkeypatch.setattr(reply, "_candidates", candidates)
    monkeypatch.setattr(reply.answer, "request_who", lambda *args: {})
    monkeypatch.setattr(reply.answer, "references", lambda *args: {})
    monkeypatch.setattr(reply.answer, "asked_on", lambda *args: None)
    monkeypatch.setattr(reply.writing, "gather_on", lambda: True)
    monkeypatch.setattr(reply.writing, "write_answer", write)
    monkeypatch.setattr(reply.tools, "RequestToolbox", lambda *args: None)
    monkeypatch.setattr(gather, "gather", lambda *args, **kwargs: selected)
    with pytest.raises(Captured):
        reply.draft_answer(event, WorkItem(1, "inquiry"), [])
    assert reads.count([]) == 1
