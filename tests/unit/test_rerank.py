"""[TEST] Jev 자료 순서 다시 세우기와 승인된 답 고르기 단위 시험."""

import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from agents import rerank
from agents.graphs import role_tools
from app.modules.documents import embedding, reply_service, search
from app.modules.memories import saved_answers
from app.modules.orchestration import staff_instructions
from app.modules.orchestration.interfaces import Incident, Scope, WorkItem


def _response(answers):
    resp = Mock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"answers": answers}
    return resp


def _doc(chunk_id, title="가정통신문", location="본문", content="[TEST] 안내", score=0.5):
    return {
        "chunk_id": chunk_id,
        "document_title": title,
        "location": location,
        "effective_from": date(2026, 11, 1),
        "content": content,
        "score": score,
    }


@contextmanager
def _fake_tx(state, conn=None):
    state["open"] = True
    state["entries"] += 1
    try:
        yield conn if conn is not None else Mock()
    finally:
        state["open"] = False


@pytest.fixture(autouse=True)
def _reset_rerank_cooldown(monkeypatch):
    monkeypatch.setattr(rerank, "_down_until", 0.0)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_fits_returns_none_without_api_key(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TYPESAFE_API_KEY", value)
    post = Mock()
    monkeypatch.setattr(rerank.httpx, "post", post)
    tx = Mock()
    monkeypatch.setattr(search, "transaction", tx)

    docs = [_doc(1, score=0.9), _doc(2, score=0.4), _doc(3, score=0.1)]
    assert rerank.fits("[TEST] 간식", [{"text": "a"}], rerank.ANSWERS) is None
    assert search.reorder(uuid4(), "[TEST] 간식", docs, 2) == docs[:2]
    assert [row["score"] for row in search.reorder(uuid4(), "[TEST] 간식", docs, 3)] == [0.9, 0.4, 0.1]
    post.assert_not_called()
    tx.assert_not_called()


def test_fits_batches_over_24_and_preserves_order(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    seen = []

    def fake_post(url, *, headers, json, timeout):
        assert url == "https://api.typesafe.ai/v1/systemone"
        assert headers["Authorization"] == "Bearer test-key"
        docs = json["state"]["docs"]
        seen.append(list(docs.keys()))
        for key in docs:
            assert key in json["questions"][key]["instructions"]
        return _response({key: {"noul": int(key[1:]) / 100} for key in docs})

    monkeypatch.setattr(rerank.httpx, "post", fake_post)
    items = [{"text": f"[TEST] {i}"} for i in range(50)]
    scores = rerank.fits("[TEST] 질문", items, rerank.ANSWERS)
    assert [len(batch) for batch in seen] == [24, 24, 2]
    assert [key for batch in seen for key in batch] == [f"d{i}" for i in range(50)]
    assert scores == [i / 100 for i in range(50)]


def test_fits_partial_batch_failure_returns_none_and_reorder_keeps_original(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    conn = Mock()
    conn.scalars.return_value.all.return_value = []
    monkeypatch.setattr(search, "transaction", lambda: _fake_tx({"open": False, "entries": 0}, conn))

    def fake_post(url, *, headers, json, timeout):
        docs = json["state"]["docs"]
        if "d24" in docs:
            raise httpx.ReadTimeout("[TEST] timeout")
        return _response({key: {"noul": 0.9} for key in docs})

    monkeypatch.setattr(rerank.httpx, "post", fake_post)
    ranked = [_doc(i, content=f"[TEST] 조각 {i}", score=round(1.0 - i * 0.01, 3)) for i in range(30)]
    assert rerank.fits("[TEST] 질문", [{"text": r["content"]} for r in ranked], rerank.ANSWERS) is None
    result = search.reorder(uuid4(), "[TEST] 질문", ranked, 5)
    assert result == ranked[:5]


@pytest.mark.parametrize(
    "answers",
    [
        {"d0": {"noul": -0.1}},
        {"d0": {"noul": 1.1}},
        {"d0": {"noul": float("nan")}},
        {"d0": {"noul": True}},
        {"d0": {"noul": "0.5"}},
        {"d0": {"noul": None}},
        {},
        {"d0": {}},
    ],
)
def test_fits_rejects_invalid_answers(monkeypatch, answers):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    monkeypatch.setattr(rerank.httpx, "post", lambda *a, **kw: _response(answers))
    assert rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS) is None


def test_reorder_sorts_by_jev_probability_and_keeps_tie_order(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    conn = Mock()
    conn.scalars.return_value.all.return_value = []
    monkeypatch.setattr(search, "transaction", lambda: _fake_tx({"open": False, "entries": 0}, conn))
    monkeypatch.setattr(rerank, "fits", lambda q, docs, ins: [0.2123, 0.8567, 0.8567, 0.1])

    ranked = [_doc(10, score=0.9), _doc(20, score=0.6), _doc(30, score=0.5), _doc(40, score=0.2)]
    result = search.reorder(uuid4(), "[TEST] 질문", ranked, 3)
    assert [row["chunk_id"] for row in result] == [20, 30, 10]
    assert [row["score"] for row in result] == [0.857, 0.857, 0.212]


def test_reorder_masks_child_names_and_sensitive_info(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    conn = Mock()
    conn.scalars.return_value.all.return_value = ["하늘", "노을"]
    monkeypatch.setattr(search, "transaction", lambda: _fake_tx({"open": False, "entries": 0}, conn))
    captured = []

    def fake_post(url, *, headers, json, timeout):
        captured.append(json)
        return _response({key: {"noul": 0.5} for key in json["state"]["docs"]})

    monkeypatch.setattr(rerank.httpx, "post", fake_post)
    secret = "하늘 노을 010-1234-5678 900101-1234567 123-456-789012 parent@example.invalid"
    ranked = [
        _doc(1, title=f"[TEST] 제목 {secret}", location=f"위치 {secret}", content=f"본문 {secret}"),
        _doc(2, title="[TEST] 일반", location="본문", content="[TEST] 공지"),
    ]
    search.reorder(uuid4(), f"[TEST] 질문 {secret}", ranked, 2)
    sent = json.dumps(captured[0]["state"], ensure_ascii=False)
    for leaked in ("하늘", "노을", "010-1234-5678", "900101-1234567", "123-456-789012", "parent@example.invalid"):
        assert leaked not in sent


def test_fits_raises_when_holding_db_connection(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: True)
    post = Mock()
    monkeypatch.setattr(rerank.httpx, "post", post)
    with pytest.raises(RuntimeError, match="DB 연결"):
        rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS)
    post.assert_not_called()


def test_call_sites_release_connection_before_reorder(monkeypatch):
    org, room, teacher, child = uuid4(), uuid4(), uuid4(), uuid4()
    scope = Scope(org, room, teacher, date(2026, 12, 31), child_id=child, teacher_id=teacher)
    event = Incident(org, uuid4(), "request", uuid4(), 1, "inquiry", scope, "[TEST]")
    item = WorkItem(1, "inquiry")
    sample = [_doc(1, content="[TEST] 조각")]

    # 1) role_tools.Toolbox._invoke
    rt_state = {"open": False, "entries": 0, "limit": None, "reorder_open": None}
    ports = Mock()
    ports.transaction.side_effect = lambda: _fake_tx(rt_state)

    def rt_docs(conn, o, s, job, doc_type, query, limit=8):
        rt_state["limit"] = limit
        assert rt_state["open"] is True
        return sample

    def rt_reorder(o, q, rows, top_k):
        rt_state["reorder_open"] = rt_state["open"]
        assert top_k == 8
        return rows[:top_k]

    ports.reply.documents.side_effect = rt_docs
    monkeypatch.setattr(search, "reorder", rt_reorder)
    box = role_tools.Toolbox(ports, event, item, {})
    assert box._invoke("documents", {"doc_type": "notice", "query": "[TEST] 간식"}) == sample
    assert rt_state["limit"] == search.POOL and rt_state["reorder_open"] is False

    # 2) reply_service.draft_answer -> more()
    rs_state = {"open": False, "entries": 0, "limit": None, "reorder_open": None}
    monkeypatch.setattr(reply_service, "transaction", lambda: _fake_tx(rs_state))
    monkeypatch.setattr(reply_service, "request_input", lambda conn, inc: {
        "id": inc.source_id, "org_id": org, "requester_id": teacher, "child_id": child,
        "classroom_id": room, "type": "inquiry", "intent": "ask", "urgency": "normal",
        "risk_level": "normal", "body": "[TEST] 간식 뭐예요?", "created_at": date(2026, 12, 31),
    })
    monkeypatch.setattr(reply_service.requests, "get_request", lambda *a, **kw: {
        "id": event.source_id, "intent": "ask", "risk_level": "normal", "urgency": "normal",
    })
    monkeypatch.setattr(reply_service, "current_input", lambda *a: True)
    monkeypatch.setattr(reply_service.ports, "other_child_names", lambda *a: [])
    monkeypatch.setattr(reply_service, "read_earlier", lambda *a: None)
    monkeypatch.setattr(reply_service, "_candidates", lambda *a: [])
    monkeypatch.setattr(reply_service.writing, "gather_on", lambda: False)
    monkeypatch.setattr(reply_service.answer, "request_who", lambda req: {})
    monkeypatch.setattr(reply_service.answer, "protected_names", lambda who: ())
    monkeypatch.setattr(reply_service.answer, "references", lambda *a, **kw: {})
    monkeypatch.setattr(reply_service.answer, "asked_on", lambda req: scope.today)
    monkeypatch.setattr(reply_service, "_verify", lambda conn, s, job, ev: [])
    monkeypatch.setattr(reply_service, "_photo_teacher_note", lambda *a: None)

    def rs_docs(conn, o, s, job, kind, query, limit=8):
        rs_state["limit"] = limit
        assert rs_state["open"] is True
        return sample

    def rs_reorder(o, q, rows, top_k):
        rs_state["reorder_open"] = rs_state["open"]
        assert top_k == 8
        return rows[:top_k]

    def fake_write(body, cands, writer, checker, **kw):
        kw["more"]()
        return {"text": "[TEST] 답", "no_evidence": True, "evidence": [], "check_result": {"passed": True, "attempt": 1}}

    monkeypatch.setattr(reply_service, "documents", rs_docs)
    monkeypatch.setattr(reply_service.search, "reorder", rs_reorder)
    monkeypatch.setattr(reply_service.writing, "write_answer", fake_write)
    reply_service.draft_answer(event, item, [])
    assert rs_state["limit"] == search.POOL and rs_state["reorder_open"] is False

    # 3) staff_instructions._reply -> search
    si_state = {"open": False, "entries": 0, "limit": None, "reorder_open": None}
    monkeypatch.setattr(staff_instructions, "transaction", lambda: _fake_tx(si_state))
    monkeypatch.setattr(staff_instructions.supervisor, "about", lambda req: None)
    monkeypatch.setattr(staff_instructions, "Door", lambda *a: Mock())

    def si_docs(conn, o, s, job, kind, query, limit=8):
        si_state["limit"] = limit
        assert si_state["open"] is True
        return sample

    def si_reorder(o, q, rows, top_k):
        si_state["reorder_open"] = si_state["open"]
        assert top_k == 8
        return rows[:top_k]

    def fake_draft(question, find, *a, **kw):
        find("notice", "[TEST] 간식")
        return {"text": "[TEST] 답", "no_evidence": True, "evidence": [], "check_result": {"passed": True, "attempt": 1}}

    monkeypatch.setattr(staff_instructions.ports, "documents", si_docs)
    monkeypatch.setattr(staff_instructions.doc_search, "reorder", si_reorder)
    monkeypatch.setattr(staff_instructions.answer, "draft_answer", fake_draft)
    staff_instructions._reply(ports, event, item, "[TEST] 간식")
    assert si_state["limit"] == search.POOL and si_state["reorder_open"] is False


def _saved_req(body="[TEST] 11월 오후 간식은 뭐예요?"):
    return {"id": uuid4(), "org_id": uuid4(), "classroom_id": uuid4(), "type": "inquiry", "body": body}


def _patch_saved_db(monkeypatch, rows, names=()):
    state = {"open": False, "entries": 0, "sql": ""}

    class FakeConn:
        def execute(self, stmt, params=None):
            state["sql"] = str(stmt)
            res = Mock()
            res.mappings.return_value.all.return_value = rows
            return res

        def scalars(self, stmt, params=None):
            return list(names)

    monkeypatch.setattr(embedding, "enabled", lambda: True)
    monkeypatch.setattr(embedding, "embed", lambda texts: [[0.1] * 1024])
    monkeypatch.setattr(saved_answers, "transaction", lambda: _fake_tx(state, FakeConn()))
    recorded = []
    monkeypatch.setattr(saved_answers, "answer_search", lambda req, outcome, sim=None: recorded.append((outcome, sim)))
    return state, recorded


def test_saved_answer_rejects_similar_but_wrong_question(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    rows = [{"question": "[TEST] 11월 오전 간식은 뭐예요?", "answer": "[TEST] 바나나예요.",
             "approved_at": date(2026, 11, 1), "similarity": 0.96}]
    state, recorded = _patch_saved_db(monkeypatch, rows)
    seen = {}

    def fake_fits(question, docs, instructions):
        assert state["open"] is False
        seen.update(question=question, docs=docs, instructions=instructions)
        return [0.08]

    monkeypatch.setattr(rerank, "fits", fake_fits)
    assert saved_answers.find_saved_answer(_saved_req()) is None
    assert "LIMIT 10" in state["sql"]
    assert seen["instructions"] == rerank.REUSABLE
    assert seen["docs"] == [{"earlier_question": rows[0]["question"], "approved_answer": rows[0]["answer"]}]
    assert recorded == [("below_threshold", 0.96)]


def test_saved_answer_picks_highest_fit_among_candidates(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    rows = [
        {"question": "[TEST] 11월 오전 간식", "answer": "[TEST] 사과", "approved_at": date(2026, 11, 1), "similarity": 0.96},
        {"question": "[TEST] 오후 간식 안내", "answer": "[TEST] 고구마", "approved_at": date(2026, 11, 2), "similarity": 0.72},
    ]
    _, recorded = _patch_saved_db(monkeypatch, rows)
    monkeypatch.setattr(rerank, "fits", lambda q, docs, ins: [0.05, 0.91])
    found = saved_answers.find_saved_answer(_saved_req())
    assert found == {"question": rows[1]["question"], "answer": rows[1]["answer"], "approved_at": rows[1]["approved_at"]}
    assert recorded == [("used", 0.72)]


@pytest.mark.parametrize("key, fail, sim, outcome, used", [
    ("", False, 0.85, "used", True),
    ("", False, 0.79, "below_threshold", False),
    ("test-key", True, 0.85, "used", True),
    ("test-key", True, 0.79, "below_threshold", False),
])
def test_saved_answer_falls_back_to_similarity_rule_on_jev_failure_or_no_key(monkeypatch, key, fail, sim, outcome, used):
    if key:
        monkeypatch.setenv("TYPESAFE_API_KEY", key)
    else:
        monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    rows = [{"question": "[TEST] 오전 간식", "answer": "[TEST] 우유", "approved_at": date(2026, 11, 1), "similarity": sim}]
    _, recorded = _patch_saved_db(monkeypatch, rows)
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    if fail:
        monkeypatch.setattr(rerank.httpx, "post", Mock(side_effect=httpx.ConnectError("[TEST] down")))
    found = saved_answers.find_saved_answer(_saved_req())
    assert (found is not None) is used
    assert recorded == [(outcome, sim)]


def test_saved_answer_masks_names_and_sensitive_before_jev(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    secret = "하늘 노을 010-1234-5678 parent@example.invalid"
    rows = [{"question": f"[TEST] 질문 {secret}", "answer": f"[TEST] 답 {secret}",
             "approved_at": date(2026, 11, 1), "similarity": 0.90}]
    _patch_saved_db(monkeypatch, rows, names=["하늘", "노을"])
    captured = []

    def fake_post(url, *, headers, json, timeout):
        captured.append(json)
        return _response({"d0": {"noul": 0.9}})

    monkeypatch.setattr(rerank.httpx, "post", fake_post)
    saved_answers.find_saved_answer(_saved_req(f"[TEST] 간식 {secret}"))
    sent = json.dumps(captured[0]["state"], ensure_ascii=False)
    for leaked in ("하늘", "노을", "010-1234-5678", "parent@example.invalid"):
        assert leaked not in sent


def test_fits_skips_post_for_cooldown_then_retries_and_resets(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(rerank, "monotonic", lambda: now[0])
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    post = Mock(side_effect=httpx.ReadTimeout("[TEST] timeout"))
    monkeypatch.setattr(rerank.httpx, "post", post)

    assert rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS) is None
    assert post.call_count == 1
    assert rerank._down_until == 130.0

    # 30초 안에는 post를 다시 부르지 않는다.
    now[0] = 110.0
    assert rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS) is None
    assert post.call_count == 1

    # 쉬는 중에도 DB 연결 보유 검사는 먼저 수행한다.
    monkeypatch.setattr("app.core.db.holding", lambda: True)
    with pytest.raises(RuntimeError, match="DB 연결"):
        rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS)
    assert post.call_count == 1

    # 30초가 지나면 다시 부르고, 성공하면 쿨다운이 풀린다.
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    now[0] = 130.0
    post.side_effect = None
    post.return_value = _response({"d0": {"noul": 0.75}})
    assert rerank.fits("[TEST] 질문", [{"text": "[TEST] 글"}], rerank.ANSWERS) == [0.75]
    assert post.call_count == 2
    assert rerank._down_until == 0.0


def test_more_runs_reorder_in_parallel_and_preserves_order(monkeypatch):
    org, room, teacher, child = uuid4(), uuid4(), uuid4(), uuid4()
    scope = Scope(org, room, teacher, date(2026, 12, 31), child_id=child, teacher_id=teacher)
    event = Incident(org, uuid4(), "request", uuid4(), 1, "inquiry", scope, "[TEST]")
    item = WorkItem(1, "inquiry")
    kinds = ("notice", "schedule", "menu", "policy")
    by_kind = {kind: [_doc((idx + 1) * 10, content=f"[TEST] {kind}", score=0.9)] for idx, kind in enumerate(kinds)}
    state = {"open": False, "entries": 0}

    monkeypatch.setattr(reply_service, "transaction", lambda: _fake_tx(state))
    monkeypatch.setattr(reply_service, "request_input", lambda conn, inc: {
        "id": inc.source_id, "org_id": org, "requester_id": teacher, "child_id": child,
        "classroom_id": room, "type": "inquiry", "intent": "ask", "urgency": "normal",
        "risk_level": "normal", "body": "[TEST] 간식 뭐예요?", "created_at": date(2026, 12, 31),
    })
    monkeypatch.setattr(reply_service.requests, "get_request", lambda *a, **kw: {
        "id": event.source_id, "intent": "ask", "risk_level": "normal", "urgency": "normal",
    })
    monkeypatch.setattr(reply_service, "current_input", lambda *a: True)
    monkeypatch.setattr(reply_service.ports, "other_child_names", lambda *a: [])
    monkeypatch.setattr(reply_service, "read_earlier", lambda *a: None)
    monkeypatch.setattr(reply_service, "_candidates", lambda *a: [])
    monkeypatch.setattr(reply_service, "_queries", lambda body: ["[TEST] 간식"])
    monkeypatch.setattr(reply_service.writing, "gather_on", lambda: False)
    monkeypatch.setattr(reply_service.answer, "request_who", lambda req: {})
    monkeypatch.setattr(reply_service.answer, "protected_names", lambda who: ())
    monkeypatch.setattr(reply_service.answer, "references", lambda *a, **kw: {})
    monkeypatch.setattr(reply_service.answer, "asked_on", lambda req: scope.today)
    monkeypatch.setattr(reply_service, "_verify", lambda conn, s, job, ev: [])
    monkeypatch.setattr(reply_service, "_photo_teacher_note", lambda *a: None)
    monkeypatch.setattr(reply_service, "documents", lambda conn, o, s, job, kind, query, limit=8: by_kind[kind])

    trace_var = ContextVar("test_more_trace", default=None)
    barrier = threading.Barrier(4, timeout=2.0)
    done = {cid: threading.Event() for cid in (10, 20, 30, 40)}
    finished = []
    finished_lock = threading.Lock()
    seen_trace = []

    def fake_reorder(o, query, rows, top_k):
        assert state["open"] is False
        assert top_k == 8
        seen_trace.append(trace_var.get())
        cid = rows[0]["chunk_id"]
        barrier.wait()
        # 40 → 30 → 20 → 10 역순으로 끝나도 결과 순서는 원래대로여야 한다.
        if cid < 40:
            assert done[cid + 10].wait(timeout=2.0)
        with finished_lock:
            finished.append(cid)
        done[cid].set()
        return rows[:top_k]

    monkeypatch.setattr(reply_service.search, "reorder", fake_reorder)
    extra = []

    def fake_write(body, cands, writer, checker, **kw):
        token = trace_var.set("trace-ok")
        try:
            extra.extend(kw["more"]())
        finally:
            trace_var.reset(token)
        return {"text": "[TEST] 답", "no_evidence": True, "evidence": [], "check_result": {"passed": True, "attempt": 1}}

    monkeypatch.setattr(reply_service.writing, "write_answer", fake_write)
    reply_service.draft_answer(event, item, [])

    assert finished == [40, 30, 20, 10]
    assert seen_trace == ["trace-ok"] * 4
    assert [row["chunk_id"] for row in extra] == [10, 20, 30, 40]


def test_reorder_scores_single_candidate_with_jev(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr("app.core.db.holding", lambda: False)
    state = {"open": False, "entries": 0}
    conn = Mock()
    conn.scalars.return_value.all.return_value = []
    monkeypatch.setattr(search, "transaction", lambda: _fake_tx(state, conn))
    post = Mock(return_value=_response({"d0": {"noul": 0.1234}}))
    monkeypatch.setattr(rerank.httpx, "post", post)

    result = search.reorder(uuid4(), "[TEST] 질문", [_doc(1, score=0.95)], 8)
    assert post.call_count == 1
    assert len(result) == 1
    assert result[0]["chunk_id"] == 1
    assert result[0]["score"] == 0.123

    assert search.reorder(uuid4(), "[TEST] 질문", [], 8) == []
    assert post.call_count == 1
    assert state["entries"] == 1
