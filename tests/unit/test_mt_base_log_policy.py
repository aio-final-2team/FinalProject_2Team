"""[TEST] 기록 수준과 본문을 남기지 않는 수정량 계산."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest

from app.core import config

PRIVATE = "[TEST] 오늘 상담 기록"


def test_defaults_and_overrides(monkeypatch):
    from app.core.log_policy import is_debug

    for key in ("LOG_DETAIL", "AI_RUN_RETENTION_DAYS", "ACCESS_LOG_RETENTION_DAYS"):
        monkeypatch.delenv(key, raising=False)
    basic = config.load_settings()
    assert (basic.log_detail, basic.ai_run_retention_days, basic.access_log_retention_days) == ("basic", 30, 730)
    monkeypatch.setattr(config, "settings", basic)
    assert not is_debug()
    monkeypatch.setenv("LOG_DETAIL", "debug")
    monkeypatch.setenv("AI_RUN_RETENTION_DAYS", "14")
    monkeypatch.setenv("ACCESS_LOG_RETENTION_DAYS", "800")
    debug = config.load_settings()
    monkeypatch.setattr(config, "settings", debug)
    assert is_debug() and (debug.ai_run_retention_days, debug.access_log_retention_days) == (14, 800)


@pytest.mark.parametrize(("key", "value"), [
    ("LOG_DETAIL", "all"), ("AI_RUN_RETENTION_DAYS", "0"),
    ("ACCESS_LOG_RETENTION_DAYS", "-1"), ("AI_RUN_RETENTION_DAYS", "1.5"),
])
def test_invalid_settings(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        config.load_settings()


def test_edit_and_fingerprint():
    from app.core.log_policy import edit_metrics, fingerprint

    start = datetime(2026, 1, 10, tzinfo=UTC)
    result = edit_metrics(PRIVATE, PRIVATE + "🙂", start, start + timedelta(seconds=35), start + timedelta(minutes=1))
    assert result == {"ai_chars": len(PRIVATE), "final_chars": len(PRIVATE) + 1, "edit_distance": 1,
                      "edit_ratio": 1 / (len(PRIVATE) + 1), "unchanged": False,
                      "seconds_draft_to_confirm": 35, "seconds_confirm_to_send": 25}
    assert fingerprint(PRIVATE) == {"chars": len(PRIVATE), "sha": hashlib.sha256(PRIVATE.encode()).hexdigest()}
    assert PRIVATE not in str((result, fingerprint(PRIVATE)))
    assert edit_metrics("", "") == dict(result, ai_chars=0, final_chars=0, edit_distance=0, edit_ratio=0,
                                        unchanged=True, seconds_draft_to_confirm=None, seconds_confirm_to_send=None)
    assert edit_metrics("가", "나", start, start - timedelta(seconds=1))["seconds_draft_to_confirm"] is None
    assert fingerprint({"a": 1, "b": PRIVATE}) == fingerprint({"b": PRIVATE, "a": 1})
    assert edit_metrics({"문장": PRIVATE}, {"문장": PRIVATE + "!"})["edit_distance"] == 1


def test_character_distance_matches_reference():
    from app.core.log_policy import edit_metrics

    def reference(a, b):
        row = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            prev, row = row, [i]
            for j, y in enumerate(b, 1):
                row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
        return row[-1]

    words = ["".join(chars) for n in range(4) for chars in product("가나🙂", repeat=n)]
    for a, b in product(words, repeat=2):
        result = edit_metrics(a, b)
        assert result["edit_distance"] == reference(a, b)
        assert result["unchanged"] == (a == b)
    assert edit_metrics("가나" * 4000, "가다" * 4000)["edit_distance"] == 4000


def test_recording_never_changes_caller_result(monkeypatch, caplog):
    from app.core import ai_runs, db
    from app.core.access_log import record_access

    calls = []

    def fail():
        calls.append(1)
        raise ConnectionError(PRIVATE)

    monkeypatch.setattr(db, "transaction", fail)
    monkeypatch.setattr(db, "get_engine", fail)
    for backend in ("mock", "db"):
        monkeypatch.setattr(config, "settings", replace(config.settings, data_backend=backend))
        with pytest.raises(RuntimeError, match="original"):
            with ai_runs.ai_run("reply", "writer"):
                ai_runs.note_used(memory_ids=[1])
                ai_runs.note_issues(["citation"])
                ai_runs.record(model="test", output_text=PRIVATE)
                record_access(user=None, action="login", resource_type="session", result="failed")
                raise RuntimeError("original")
        if backend == "mock":
            assert not calls
    assert len(calls) == 2
    assert "ConnectionError" in caplog.text and PRIVATE not in caplog.text


def test_nested_subjects_and_copied_context_do_not_mix(monkeypatch):
    from contextvars import copy_context
    from uuid import uuid4

    from app.core import ai_runs

    rows = []
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db"))
    monkeypatch.setattr(ai_runs, "write", lambda sql, params: rows.append(params) or uuid4())
    org, other, child, sibling, target = (uuid4() for _ in range(5))
    with ai_runs.ai_run("daily_note", "writer", org_id=org, trace_id=PRIVATE):
        with ai_runs.ai_run("daily_note", "writer", child_id=child, target_type="note", target_id=target):
            ai_runs.note_used([3])
            branch = copy_context()
            branch.run(ai_runs.note_used, [5])
            branch.run(ai_runs.record, model="test", output_text=PRIVATE)
            ai_runs.record(model="test", output_text=PRIVATE)
            with ai_runs.ai_run("daily_note", "writer", child_id=sibling):
                ai_runs.record(model="test")
            with ai_runs.ai_run("reply", "writer", org_id=other):
                ai_runs.record(model="test")
    parallel, first, second, outside = rows
    assert first["org"] == second["org"] == str(org)
    assert first["child"] == str(child) and second["child"] == str(sibling)
    assert outside["org"] == str(other) and outside["child"] is None
    assert parallel["memories"] == "[3, 5]" and first["memories"] == "[3]"
    assert second["memories"] == outside["memories"] == "[]"
    assert second["target_id"] is outside["target_id"] is None
    assert PRIVATE not in str(rows)


def test_failed_write_does_not_attach_issues_to_next_model(monkeypatch, caplog):
    from uuid import uuid4

    from app.core import ai_runs

    rows = []

    def write(sql, params):
        rows.append(params)
        if len(rows) == 1:
            raise OSError(PRIVATE)
        return uuid4()

    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db", log_detail="debug"))
    monkeypatch.setattr(ai_runs, "write", write)
    with ai_runs.ai_run("reply", "checker"):
        ai_runs.note_issues(["citation"])
        ai_runs.record(model="test", output_text=PRIVATE)
        ai_runs.note_issues(["wrong_date"])
        ai_runs.record(model="test")
    assert "citation" in rows[0]["codes"]
    assert rows[1]["codes"] == "{}" and rows[1]["detail"] is None
    assert "OSError" in caplog.text and PRIVATE not in caplog.text + str(rows)
