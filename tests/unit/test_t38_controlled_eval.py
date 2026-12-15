"""T38 통제 평가 도구가 대역 모델로 두 조건(재작성 0회·최대 2회)을 끝까지 도는지 본다. 네트워크·API 비용 없음."""

import pytest

from agents.graphs import daily_note
from tools import t38_controlled_eval as tool


@pytest.fixture(scope="module")
def manifest():
    return tool.load_cases()


def test_cases_match_plan_and_virtual_fixtures(manifest):
    assert tool.validate_cases(manifest) == {
        "count": 20, "by_type": {"normal": 4, "unsupported": 6, "omission": 6, "unresolved": 4}}


@pytest.mark.parametrize("max_returns", [0, 2])
def test_offline_run_reaches_expected_end_and_restores_limit(manifest, max_returns):
    rows = [tool.run_case(case, max_returns) for case in manifest["cases"]]
    assert daily_note.MAX_RETURNS == 2
    assert all(row["status"] == "COMPLETE" and row["calls"] == 0 for row in rows)
    expected = {c["id"]: c["offline_expected_end"][str(max_returns)] for c in manifest["cases"]}
    assert {row["id"]: row["end"] for row in rows} == expected
    assert all(row["return_count"] <= max_returns for row in rows)
    summary = tool.summarize(rows)
    assert summary["silent_failures"] == 0
    assert summary["first_content_pass"] == "4/20"
    if max_returns == 0:
        assert summary["final_content_pass"] == "4/20"
        assert summary["correction_success"] == "해당 없음"
        assert summary["handoffs"] == {"return_limit": 16}
    else:
        assert summary["final_content_pass"] == "16/20"
        assert summary["correction_success"] == "12/16"
        assert summary["handoffs"] == {"return_limit": 4}


def test_unresolved_case_hands_off_with_open_check(manifest):
    case = next(c for c in manifest["cases"] if c["id"] == "X-01")
    row = tool.run_case(case, 2)
    assert row["end"] == "handoff" and row["handoff_reason"] == "return_limit"
    assert "return_limit" in row["open_check_kinds"] and row["safe_handoff"]
    assert [e["source"] for e in row["logical_calls"] if e["role"] == "DOCUMENT"] == ["injected"] * 3


def test_estimate_fits_cap(manifest):
    calls = tool.estimate(manifest)
    assert calls["returns-0"] == {"min": 24, "max": 24}
    assert calls["returns-2"] == {"min": 56, "max": 96}
    assert calls["both"]["max"] <= tool.CAP_LIMIT


def test_ledger_stops_at_cap(tmp_path):
    ledger = tool.Ledger(tmp_path / "calls.jsonl", 2)
    assert ledger.reserve(case="a") == 1 and ledger.reserve(case="b") == 2
    with pytest.raises(tool.CallLimitReached):
        ledger.reserve(case="c")


def test_live_path_counts_calls_and_usage_with_fake_client(manifest, tmp_path, monkeypatch):
    """실제 호출 경로를 가짜 OpenAI 클라이언트로 돌려 호출 기록·토큰·상한이 남는지 본다(네트워크 없음)."""
    import json
    from types import SimpleNamespace

    import openai

    case = next(c for c in manifest["cases"] if c["id"] == "N-01")

    class FakeClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def create(self, model, messages, response_format):
            draft = "draft" in json.loads(messages[1]["content"])
            text = (json.dumps({"checks": [], "memo_has_other": True}) if draft
                    else json.dumps({"child": "블록 놀이를 했어요.", "requests": []}, ensure_ascii=False))
            return SimpleNamespace(model=model + "-fixed", choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
                                   usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2, total_tokens=12))

    monkeypatch.setattr(openai, "OpenAI", FakeClient)
    ledger = tool.Ledger(tmp_path / "calls.jsonl", 5)
    row = tool.run_case(case, 2, ledger=ledger)
    assert row["status"] == "COMPLETE" and row["end"] == "done" and row["content_pass"]
    assert row["calls"] == 2 and ledger.used() == 2
    assert row["usage"] == {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24}
    assert row["returned_models"] and all(m.endswith("-fixed") for m in row["returned_models"])

    capped = tool.run_case(case, 2, ledger=tool.Ledger(tmp_path / "small.jsonl", 1))
    assert capped["status"] == "LIMIT_REACHED"
