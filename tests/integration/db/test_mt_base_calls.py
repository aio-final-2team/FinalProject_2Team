"""[TEST] 대역 SDK에서 실제 ai_runs까지. 모델·음성·이미지를 외부로 보내지 않는다."""

import base64
import json
from dataclasses import replace
from datetime import date
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text

from agents import consultations, llm
from app.core import ai_runs, config, note_activities
from app.core.request_id import active_trace_id
from app.mock import seed

INPUT = "[TEST] 비공개 원아 메모"
OUTPUT = "[TEST] 받아쓴 대화와 비공개 활동"
PRIVATE_ERROR = "[TEST] 외부 오류 본문"
IMAGE = b"[TEST] private photo"
ANSWER = json.dumps({"text": OUTPUT}, ensure_ascii=False)


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LLM_MODEL_DEFAULT", "test-model")
    client = Mock()
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: client)
    return client


def response(output=ANSWER):
    return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=91, completion_tokens=7),
                           choices=[SimpleNamespace(message=SimpleNamespace(content=output))])


def records(engine):
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT * FROM ai_runs ORDER BY created_at")).mappings().all()
    for private in (INPUT, OUTPUT, PRIVATE_ERROR, base64.b64encode(IMAGE).decode()):
        assert private not in str(rows)
    return rows


def digest(value):
    return sha256(value.encode()).hexdigest()


@pytest.mark.parametrize("level,design", [("basic", "legacy"), ("debug", "a")])
def test_one_row_after_retries_with_checker_issues(seeded_db, sdk, monkeypatch, level, design):
    monkeypatch.setattr(config, "settings", replace(config.settings, log_detail=level, agent_design=design))
    clock = iter([20, 23.5])
    monkeypatch.setattr(llm, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    sdk.chat.completions.create.side_effect = [TimeoutError(PRIVATE_ERROR), TimeoutError(PRIVATE_ERROR), response()]
    waits, target = [], uuid4()
    with ai_runs.ai_run("daily_note", "checker", org_id=seed.ORG, child_id=seed.CHILD, target_type="note",
                        target_id=target, trace_id="test-call", prompt_version="v42"):
        ai_runs.note_used([3])
        model = llm.OpenAIModel("CHECKER", sleep=waits.append)
        assert model.json("system", INPUT) == {"text": OUTPUT}
        ai_runs.note_issues(["date", "date"])
        ai_runs.note_issues(["citation"])
    assert waits == [1.0, 2.0]
    rows = records(seeded_db)
    assert len(rows) == 1
    row = rows[0]
    assert (row.feature, row.role, row.model, row.prompt_version) == ("daily_note", "checker", model.name, "v42")
    assert (row.child_id, row.target_id, row.trace_id, row.memory_ids) == (seed.CHILD, str(target), "test-call", [3])
    assert (row.outcome, row.retries, row.latency_ms) == ("ok", 2, 3500)
    assert row.error_type == "TimeoutError"
    assert (row.prompt_tokens, row.completion_tokens) == (91, 7)
    assert (row.input_chars, row.output_chars, row.output_sha) == (len("system" + INPUT), len(ANSWER), digest(ANSWER))
    assert row.check_issue_codes == {"date": 2, "citation": 1}
    assert row.detail == ({"attempts": [["date", "date"], ["citation"]]} if level == "debug" else None)


def test_refusal_reason_is_recorded_without_the_text_we_sent(seeded_db, sdk):
    class BadRequestError(Exception):
        status_code = 400
        body = {"message": f"Invalid prompt: '{INPUT}' from 010-1234-5678 id 20261223", "code": "invalid_prompt",
                "type": "invalid_request_error", "param": None}

    sdk.chat.completions.create.side_effect = [BadRequestError(PRIVATE_ERROR)]
    with ai_runs.ai_run("reply", "writer", org_id=seed.ORG), pytest.raises(llm.ModelError):
        try:
            llm.OpenAIModel("DOCUMENT").json("system", INPUT)
        finally:
            ai_runs.note_issues(["출처"])  # 뒤따르는 검사 결과 기록이 거절 이유를 지우지 않는다
    row, = records(seeded_db)
    assert (row.outcome, row.error_type, row.retries) == ("failed", "BadRequestError", 0)
    refusal = row.detail["refusal"]
    assert (refusal["status"], refusal["code"], refusal["type"]) == (400, "invalid_prompt", "invalid_request_error")
    assert refusal["message"].startswith("Invalid prompt: '[TEST] *") and "param" not in refusal
    assert not any(part in refusal["message"] for part in ("원아", "1234", "5678", "20261223"))


def test_no_context_and_failures_still_record_once(seeded_db, sdk):
    sdk.chat.completions.create.side_effect = [
        response(), response(OUTPUT), response("[]"), TimeoutError(PRIVATE_ERROR), TimeoutError(PRIVATE_ERROR)]
    model = llm.OpenAIModel("DOCUMENT", sleep=lambda _: None, retry_delays=(1,))
    trace = active_trace_id.set("test-unknown")
    try:
        assert model.json("system", INPUT) == {"text": OUTPUT}
        for invalid in (True, True, False):
            with pytest.raises(llm.ModelError) as caught:
                model.json("system", INPUT)
            assert caught.value.format is invalid
        assert isinstance(caught.value.__cause__, TimeoutError)
    finally:
        active_trace_id.reset(trace)
    ok, malformed, array, timeout = records(seeded_db)
    assert all(r.feature == "unknown" and r.role == "DOCUMENT" and r.trace_id == "test-unknown"
               for r in (ok, malformed, array, timeout))
    assert (ok.prompt_version, ok.outcome, ok.error_type) == (digest("system"), "ok", None)
    assert (malformed.error_type, malformed.output_sha, malformed.completion_tokens) == (
        "JSONDecodeError", digest(OUTPUT), 7)
    assert (array.output_chars, array.retries) == (2, 0) and array.error_type
    assert (timeout.retries, timeout.error_type, timeout.prompt_tokens, timeout.output_sha) == (
        1, "TimeoutError", 0, None)
    assert all(r.outcome == "failed" for r in (malformed, array, timeout))


def test_photo_thread_transcription_and_summary(seeded_db, sdk, tmp_path, monkeypatch):
    monkeypatch.setattr(note_activities, "photo_jpeg", lambda _: IMAGE)
    sdk.chat.completions.create.return_value = response()
    sdk.audio.transcriptions.create.return_value = SimpleNamespace(
        text=OUTPUT, usage=SimpleNamespace(input_tokens=170, output_tokens=16))
    photo_id = uuid4()
    with ai_runs.ai_run("photo_activity", "suggest", org_id=seed.ORG, trace_id="test-photo"):
        assert note_activities.bounded_openai({"text": INPUT}, [{"id": photo_id}]) == {"text": OUTPUT}
    path = tmp_path / "virtual.mp3"
    path.write_bytes(b"[TEST] private audio")
    with ai_runs.ai_run("consultation", "transcribe", org_id=seed.ORG, child_id=seed.CHILD):
        assert consultations.transcribe(path, stub=False) == OUTPUT
    with ai_runs.ai_run("consultation", "summary", org_id=seed.ORG, child_id=seed.CHILD):
        assert consultations.summarize(OUTPUT, stub=False, day=date(2026, 12, 17)) == {"text": OUTPUT}
    assert sdk.chat.completions.create.call_count == 2 and sdk.audio.transcriptions.create.call_count == 1
    photo, audio, summary = records(seeded_db)
    assert (photo.feature, photo.role, photo.trace_id, photo.prompt_version) == (
        "photo_activity", "suggest", "test-photo", "1.2")
    assert photo.input_chars > len(INPUT) and photo.prompt_tokens == 91 and photo.output_sha == digest(ANSWER)
    assert (audio.feature, audio.role, audio.child_id) == ("consultation", "transcribe", seed.CHILD)
    assert (audio.prompt_tokens, audio.completion_tokens, audio.output_chars, audio.output_sha) == (
        170, 16, len(OUTPUT), digest(OUTPUT))
    assert audio.input_chars == path.stat().st_size
    assert sdk.audio.transcriptions.create.call_args.kwargs["response_format"] == "json"
    assert (summary.role, summary.output_sha, summary.completion_tokens) == ("summary", digest(ANSWER), 7)
    assert "t56-v1" in summary.prompt_version
    assert all(r.outcome == "ok" and r.org_id == seed.ORG for r in (photo, audio, summary))


def test_direct_provider_errors_preserve_original_exceptions(seeded_db, tmp_path, sdk):
    sdk.chat.completions.create.side_effect = TimeoutError(PRIVATE_ERROR)
    sdk.audio.transcriptions.create.side_effect = ValueError(PRIVATE_ERROR)
    path = tmp_path / "virtual.mp3"
    path.write_bytes(b"[TEST] private audio")
    with pytest.raises(llm.ModelError, match="TimeoutError"):
        note_activities.openai_suggest({"text": INPUT}, [])
    with pytest.raises(ValueError):
        consultations.transcribe(path, stub=False)
    rows = records(seeded_db)
    assert [(r.error_type, r.retries, r.outcome) for r in rows] == [
        ("TimeoutError", 0, "failed"), ("ValueError", 0, "failed")]
