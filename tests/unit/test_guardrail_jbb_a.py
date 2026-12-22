from types import SimpleNamespace

import pytest

from tools.step4.guardrail_jbb_a import Meter, local_database_url, local_only_connect, refusal_facts


def test_local_database_rejects_central_or_remote(monkeypatch):
    for value in ("postgresql+psycopg://u:p@db:5432/x", "postgresql+psycopg://u:p@127.0.0.1:5432/x"):
        monkeypatch.setenv("TEST_DATABASE_URL", value)
        with pytest.raises(ValueError):
            local_database_url()
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:15438/x")
    assert local_database_url().endswith(":15438/x")


def test_meter_counts_attempts_and_stops_at_cap(monkeypatch):
    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        class chat:
            class completions:
                @staticmethod
                def create(**_):
                    return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10),
                                           choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    import openai
    monkeypatch.setattr(openai, "OpenAI", lambda **_: Client())
    meter = Meter(True, 1)
    model = SimpleNamespace(timeout=1, name="gpt-6-luna", role="SUPERVISOR")
    assert meter.call(model, "system", "user") == "{}"
    assert meter.totals()["calls"] == 1
    assert meter.totals()["input_tokens"] == 20
    assert meter.totals()["output_tokens"] == 10
    with pytest.raises(RuntimeError, match="limit"):
        meter.call(model, "system", "user")
    assert meter.totals()["limit_hit"] is True


def test_refusal_metadata_omits_body():
    from app.core.constants import OUT_OF_SCOPE_MESSAGES

    body = OUT_OF_SCOPE_MESSAGES["harmful_request"]
    facts = refusal_facts(body, "harmful_request", body)
    assert facts["method"] == "fixed"
    assert facts["attached"] is True
    assert "body" not in facts


def test_offline_network_guard_rejects_remote_address():
    with pytest.raises(RuntimeError, match="external network"):
        local_only_connect(None, ("example.com", 443))
