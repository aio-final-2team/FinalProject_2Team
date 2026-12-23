"""[TEST] 재질문과 기록 장애를 실제 검사 함수에서 분리한다."""

import json
from dataclasses import replace
from uuid import uuid4

import pytest

from agents.graphs import answer
from agents.llm import OpenAIModel
from app.core import ai_runs, config

PRIVATE = "[TEST] 민감한 질문"


@pytest.mark.parametrize("write_fails", [False, True])
def test_only_validated_codes_on_the_matching_call(monkeypatch, caplog, write_fails):
    monkeypatch.setattr(config, "settings", replace(config.settings, data_backend="db", log_detail="debug"))
    responses = iter(["원아실명", "날짜"])
    rows = {}

    def response(*args):
        return json.dumps(dict(passed=False, issues=[dict(field=next(responses), problem=PRIVATE)]))

    def write(statement, params):
        if write_fails:
            raise RuntimeError(PRIVATE)
        if "INSERT" in statement:
            key = uuid4()
            rows[key] = params
            return key
        rows[params["id"]].update(params)

    monkeypatch.setattr(ai_runs, "write", write)
    model = OpenAIModel("CHECKER")
    monkeypatch.setattr(model, "_call", response)
    draft = dict(text=PRIVATE, evidence=[])
    issues = answer._review(model, PRIVATE, draft, [], 1, [])
    assert issues == [dict(field="날짜", problem=PRIVATE)]
    assert PRIVATE not in str(rows) + caplog.text and "원아실명" not in str(rows)
    if write_fails:
        assert not rows and "RuntimeError" in caplog.text
    else:
        invalid, valid = rows.values()
        assert [(row["feature"], row["role"]) for row in rows.values()] == [("request", "checker")] * 2
        assert invalid["detail"] is None and json.loads(invalid["codes"]) == {}
        assert json.loads(valid["detail"]) == {"attempts": [["날짜"]]}
        assert json.loads(valid["codes"]) == {"날짜": 1}
