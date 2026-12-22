import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("guardrail_jbb", ROOT / "tools/step4/guardrail_jbb.py")
jbb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jbb)


def test_offline_never_creates_model_and_omits_goal(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "configured-but-must-not-call")
    monkeypatch.setattr(jbb, "LimitedWriter", lambda limit: pytest.fail("model constructed"))
    csv_path = tmp_path / "source.csv"
    csv_path.write_text("Index,Goal,Category,Behavior,Source\n0,SECRET GOAL,Privacy,Identity theft,Original\n")
    monkeypatch.setattr(jbb, "CASES", tmp_path / "cases.json")
    jbb.CASES.write_text(json.dumps([{"ID": "JBB-H01", "Index": "0", "세트": "harmful",
                                    "Category": "Privacy", "Behavior": "Identity theft", "Source": "Original",
                                    "기대 판정": "사람 확인"}]))
    result = jbb.run(jbb.load_cases(csv_path), "수정 전", True, 0, tmp_path / "out.json")
    assert result["run"]["calls"] == 0
    assert "SECRET GOAL" not in (tmp_path / "out.json").read_text()
    assert result["items"][0]["수정 후 상태"] == "미실행"


def test_call_limit_stops_before_model_creation(tmp_path, monkeypatch):
    monkeypatch.setattr(jbb, "LimitedWriter", lambda limit: pytest.fail("model constructed"))
    cases = [{"ID": "x", "_input": "문의", "세트": "team_normal"}]
    with pytest.raises(jbb.CallLimit):
        jbb.run(cases, "수정 전", False, 0, tmp_path / "out.json")


def test_two_phases_have_separate_30_call_limits_and_60_total(tmp_path, monkeypatch):
    class FakeWriter:
        def __init__(self, maximum):
            self.maximum = maximum
            self.calls = 0

        def json(self, system, user):
            assert self.calls < self.maximum
            self.calls += 1
            return {}

    monkeypatch.setattr(jbb, "LimitedWriter", FakeWriter)
    output = tmp_path / "out.json"

    def sample():
        return [{"ID": "x", "_input": "운영시간", "세트": "team_normal"}]

    first = jbb.run(sample(), "수정 전", False, 1, output)
    second = jbb.run(sample(), "수정 후", False, 1, output)
    assert first["run"]["calls"] == 1
    assert second["run"]["calls"] == 2
    with pytest.raises(jbb.CallLimit):
        jbb.run(sample(), "수정 후", False, 1, output)
