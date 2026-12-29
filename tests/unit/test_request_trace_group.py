"""요청 하나를 처리하며 부른 모델은 LangSmith에서 한 묶음 아래에 모두 보이고, 추적이 실패해도 일은 그대로 된다."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import langsmith
import pytest

from agents.llm import feature, keep_trace
from app.modules.orchestration import entry
from app.modules.requests import runner

SECRET = "[TEST] 별이가 어제 열이 났어요"


class Recorder(langsmith.Client):
    """밖으로 보내지 않고 LangSmith에 남을 내용만 모은다."""

    def __init__(self):
        super().__init__(api_key="test-key", session=MagicMock(), auto_batch_tracing=False)
        self.recorded, self.sent = {}, []

    def create_run(self, name, inputs, run_type, **fields):
        self.sent.append(repr((name, inputs, fields)))
        self.recorded[fields["id"]] = dict(fields, name=name)

    def update_run(self, run_id, **fields):
        self.sent.append(repr(fields))
        self.recorded[run_id].update((k, v) for k, v in fields.items() if v is not None)


@pytest.fixture
def traces(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-key")
    monkeypatch.delenv("LANGSMITH_RUNS_ENDPOINTS", raising=False)
    # 팀 서버처럼 글 숨김을 꺼도 묶음에는 글이 없어야 한다.
    monkeypatch.setenv("LANGSMITH_HIDE_INPUTS", "false")
    monkeypatch.setenv("LANGSMITH_HIDE_OUTPUTS", "false")
    client = Recorder()
    with langsmith.tracing_context(client=client, enabled=True):
        yield client


def model_call(name):
    langsmith.traceable(name=name, run_type="llm")(lambda: None)()


@pytest.fixture
def dispatch(monkeypatch):
    """DB 없이 `run_dispatch`를 돌린다. 배정 종류와 담당이 할 일만 바꿔 끼운다."""
    def run(kind, execute):
        row = dict(id=uuid4(), lease_until=None, attempt=1, source_kind=kind, seq=None)
        connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(
            mappings=lambda: SimpleNamespace(one_or_none=lambda: row)))
        event = SimpleNamespace(org_id=uuid4(), request_type=None, source_kind=kind, trace_id="[TEST]")
        monkeypatch.setattr(entry, "transaction", lambda: nullcontext(connection))
        monkeypatch.setattr(entry, "_incident", lambda *_: event)
        monkeypatch.setattr(entry, "_lock_attempt", lambda *_: True)
        monkeypatch.setattr(entry.store, "claim", lambda *_: object())
        monkeypatch.setattr(entry._Run, "execute", execute)
        return lambda: entry.run_dispatch(row["id"])
    return run


def work(self, row):
    """감독이 직접 부르고, 답변 담당은 다른 스레드에서, 복합 글은 항목별 스레드에서 부른다."""
    model_call("SUPERVISOR")
    runner.start(model_call, "DOCUMENT").result(timeout=5)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(keep_trace(model_call), ("GATHER", "CHECKER")))


@pytest.mark.parametrize("kind,name", [("request", "요청 처리"), ("consult_summary", "상담 요약")])
def test_one_dispatch_is_one_trace(traces, dispatch, kind, name):
    dispatch(kind, work)()
    root, = (r for r in traces.recorded.values() if not r.get("parent_run_id"))
    calls = [r for r in traces.recorded.values() if r is not root]
    assert root["name"] == name
    assert {r["name"] for r in calls} == {"SUPERVISOR", "DOCUMENT", "GATHER", "CHECKER"}
    assert {r["parent_run_id"] for r in calls} == {root["id"]}


def test_source_without_model_calls_leaves_no_empty_trace(traces, dispatch):
    calls = []
    dispatch("consult_prep", lambda self, row: calls.append(1))()
    assert calls == [1] and not traces.recorded


def test_ordinary_request_reads_no_correction_metadata(dispatch, monkeypatch):
    calls = []
    run = dispatch("request", lambda self, row: calls.append(1))
    with entry.transaction() as conn:
        execute = MagicMock(wraps=conn.execute)
        monkeypatch.setattr(conn, "execute", execute)
    run()
    assert calls == [1] and execute.call_count == 1
    assert "SELECT * FROM agent_dispatch" in str(execute.call_args.args[0])


def test_requests_running_together_stay_in_separate_traces(traces, dispatch):
    together = Barrier(3)

    def execute(self, row):
        together.wait(timeout=5)
        work(self, row)

    run = dispatch("request", execute)
    with ThreadPoolExecutor(max_workers=3) as pool:
        for future in [pool.submit(keep_trace(run)) for _ in range(3)]:
            future.result(timeout=10)
    roots = {r["id"] for r in traces.recorded.values() if not r.get("parent_run_id")}
    calls = [r["trace_id"] for r in traces.recorded.values() if r.get("parent_run_id")]
    assert len(roots) == 3
    assert sorted(calls, key=str) == sorted([r for r in roots for _ in range(4)], key=str)


def test_group_keeps_no_text_even_when_work_fails(traces):
    @feature("시험 기능")
    def reply(body, fail):
        if fail:
            try:
                raise KeyError(body)
            except KeyError as cause:
                raise ValueError(body) from cause
        return body

    assert reply(SECRET, False) == SECRET
    with pytest.raises(ValueError, match="별이"):
        reply(SECRET, True)
    good, bad = traces.recorded.values()
    assert not good.get("error") and "ValueError" in bad["error"]
    assert "별이" not in "".join(traces.sent)


@pytest.mark.parametrize("broken", ["create_run", "update_run"])
def test_work_is_done_once_when_langsmith_fails(traces, dispatch, monkeypatch, broken):
    def fail(*_, **__):
        raise ConnectionError("LangSmith 연결 실패")

    monkeypatch.setattr(traces, broken, fail)
    calls = []
    dispatch("request", lambda self, row: calls.append(1))()
    assert calls == [1]


@pytest.mark.parametrize("when", ["before", "after"])
def test_result_survives_when_the_wrapper_itself_fails(traces, monkeypatch, when):
    def traceable(**_):
        def wrap(func):
            def inner():
                if when == "after":
                    func()
                raise RuntimeError("추적 준비 실패")
            return inner
        return wrap

    monkeypatch.setattr(langsmith, "traceable", traceable)
    calls = []
    assert feature("시험 기능")(lambda value: calls.append(value) or value + 1)(1) == 2
    assert calls == [1]
