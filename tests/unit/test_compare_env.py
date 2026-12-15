"""비교 환경은 실시간 시계·외부 조회·실제 키 없이 시험한다."""

from datetime import UTC, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agents import llm
from tools.eval_compare import env

JEV_SAMPLE = Path(__file__).parent / "fixtures/compare/jev.jsonl"


def test_clocks_and_saved_inputs_are_independent():
    first = env.clock()
    second = env.clock(env.START + timedelta(days=1))
    assert first.now(UTC) == env.START
    assert second.now(env.KST).isoformat() == "2026-12-10T14:00:00+09:00"
    assert first.today().day == 9
    day = second.today().date()
    env.forecast(day)["precipitation"].clear()
    assert env.forecast(day)["precipitation"][0]["type"] == "비"
    assert env.law_article("infection")["topic"]["article"] == "제8조"
    assert env.law_article("unknown") is None
    assert env.jev_scores(JEV_SAMPLE)["blurry/blurry-001.jpg"] == 0.91
    assert "기침약" in env.transcripts()["consult-01"]


def test_metered_counts_each_attempt_and_cached_tokens(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("openai.OpenAI", client)
    create = client.return_value.__enter__.return_value.chat.completions.create
    usage = SimpleNamespace(prompt_tokens=70, completion_tokens=6, total_tokens=76,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=32))
    response = SimpleNamespace(model="returned", usage=usage,
                               choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))])
    create.side_effect = [TimeoutError(), response]
    calls, reserve = [], MagicMock()
    assert env.Metered("GATHER", calls, reserve, sleep=lambda _: None).json("JSON", "[TEST]") == {"ok": True}
    assert reserve.call_count == len(calls) == 2
    assert calls[0]["error_class"] == "TimeoutError"
    assert calls[1]["returned_model"] == "returned"
    assert calls[1]["usage"] == dict(prompt_tokens=70, completion_tokens=6, total_tokens=76, cached_tokens=32)
    assert create.call_args.kwargs["model"] == "gpt-6-luna"


def test_metered_limit_stops_before_transport(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr("openai.OpenAI", client)
    calls = []
    with pytest.raises(llm.ModelError):
        env.Metered("CHECKER", calls, MagicMock(side_effect=RuntimeError())).json("JSON", "[TEST]")
    assert not calls and not client.called
