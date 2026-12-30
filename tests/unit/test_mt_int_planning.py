"""[TEST] 복합 분류 진입에도 A 입력 상한과 전체 가림을 유지한다."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from agents.ask import NO_PERSON
from app.core.constants import MEMORY_DIALOGUE_MAX_CHARS
from app.modules.orchestration.entry import _Run
from app.modules.requests.supervisor import Dialogue


def test_mixed_planner_masks_before_bounding(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    body = Dialogue([{"body": "가" * MEMORY_DIALOGUE_MAX_CHARS + "010-1234-5678"},
                     {"body": "[TEST] 문의를 확인해 주세요"}])
    run = object.__new__(_Run)
    run.event = SimpleNamespace(request_type="inquiry", input_version=1,
                                scope=SimpleNamespace(today=date(2026, 12, 17)))
    run.event.source_id = "rid"
    run.event.org_id = "org"
    run.body = body
    sent = []
    from contextlib import nullcontext
    from app.modules.orchestration import entry
    from app.modules.documents import answer as documents
    monkeypatch.setattr(entry, "transaction", lambda: nullcontext(object()))
    monkeypatch.setattr(entry.commands, "get_request", lambda *_: {"type": "inquiry"})
    monkeypatch.setattr(entry.commands, "messages", lambda *_: [])
    monkeypatch.setattr(documents, "request_who", lambda _: {"role": "학부모", "child": None,
                                                                "today": date(2026, 12, 23)})

    class Captured(Exception):
        pass

    def observe(system, user):
        sent.append(json.loads(user)["body"])
        raise Captured

    run.json = observe
    with pytest.raises(Captured):
        run.execute({"seq": None})
    assert len(sent) == 1 and len(sent[0]) <= MEMORY_DIALOGUE_MAX_CHARS
    assert "010" not in sent[0] and "1234" not in sent[0] and "5678" not in sent[0]
    assert sent[0].endswith("[TEST] 문의를 확인해 주세요")


def test_extra_reply_keeps_request_audit_context(monkeypatch):
    from contextlib import nullcontext
    from dataclasses import replace
    from datetime import date
    from uuid import uuid4

    from app.core import ai_runs, config
    from app.modules.documents import answer, reply_service
    from app.modules.orchestration import entry
    from app.modules.orchestration.interfaces import WorkItem

    org, child, key = uuid4(), uuid4(), uuid4()
    event = SimpleNamespace(org_id=org, source_id=key, input_version=1, request_type="consultation",
                            scope=SimpleNamespace(child_id=child, today=date(2026, 12, 17)))
    req = dict(body="[TEST] 문의", urgency="normal")
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    monkeypatch.setattr(entry, "transaction", lambda: nullcontext(None))
    monkeypatch.setattr(reply_service, "request_input", lambda *args: req)
    monkeypatch.setattr(reply_service, "current_input", lambda *args: True)
    monkeypatch.setattr(reply_service, "_candidates", lambda *args: [])
    monkeypatch.setattr(answer, "request_who", lambda *args: {})

    def write(*args, **kwargs):
        run = ai_runs._current.get()
        assert run is not None
        assert (run.meta["org"], run.meta["child"], run.meta["target_type"], run.meta["target_id"]) == (
            org, child, "request", key)
        assert "[TEST] 문의" not in str(run.meta)
        return dict(text="[TEST] 초안")

    monkeypatch.setattr(entry.supervisor, "about", lambda req: NO_PERSON)
    monkeypatch.setattr("agents.graphs.answer.write_answer", write)
    result = entry._extra_reply(event, WorkItem(1, "inquiry", (0, len(req["body"]))), [])
    assert result.cards[0].payload["text"] == "[TEST] 초안"
