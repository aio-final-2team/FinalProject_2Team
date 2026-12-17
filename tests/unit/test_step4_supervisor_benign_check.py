import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("supervisor_benign_check", ROOT / "tools/step4/supervisor_benign_check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_call_limit_stops_before_model_is_built(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "LimitedWriter", lambda maximum: pytest.fail("model built"))
    cases = [{"ID": "one", "묶음": "test", "request_type": "inquiry", "_question": "SECRET QUESTION"}]
    with pytest.raises(check.CallLimit):
        check.run(cases, {}, "live", 0, tmp_path / "result.json")
    assert not (tmp_path / "result.json").exists()


def test_offline_result_has_no_question_or_model_call(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "configured-but-must-not-call")
    monkeypatch.setattr(check, "LimitedWriter", lambda maximum: pytest.fail("model built"))
    cases = [{"ID": "one", "묶음": "test", "request_type": "inquiry", "_question": "SECRET QUESTION"}]
    output = tmp_path / "result.json"
    result = check.run(cases, {}, "offline", 0, output)
    assert result["run"]["calls"] == 0
    assert result["items"][0]["상태"] == "판정"
    assert "SECRET QUESTION" not in output.read_text()
