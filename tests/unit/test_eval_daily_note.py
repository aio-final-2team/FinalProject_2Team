"""평가 결과가 첫 검사와 최종 검사를 구분하는지 확인한다."""

import pytest

from tools.eval_daily_note import CallLimitReached, MeteredOpenAIModel, Usage, score, score_request


def test_api_call_cap_reserves_exactly_200_requests():
    usage = Usage(200)
    for _ in range(200):
        usage.reserve()
    with pytest.raises(CallLimitReached):
        usage.reserve()
    assert usage.summary()["calls"] == 200


def test_api_call_cap_escapes_model_error_wrapper(monkeypatch):
    def limit(*_args):
        raise CallLimitReached("limit")

    monkeypatch.setattr(MeteredOpenAIModel, "_call", limit)
    model = MeteredOpenAIModel("CHECKER", Usage(200))
    with pytest.raises(CallLimitReached):
        model.json("system", "user")


def test_score_records_rewrite_and_first_check():
    case = {"id": "ND-15", "category": "date", "memo": "내일", "must_not_include": [],
            "must_include": [], "expect_flag": True, "flag_kind": "date_check"}
    note = {"content": {"items": [{"key": "child", "value": "오늘", "source": {"type": "teacher_input"}}]},
            "open_checks": [{"kind": "date_check"}], "trace": [
                {"step": "write", "result": "ok", "lines": [{"key": "child", "value": "오늘", "request_id": None}]},
                {"step": "check", "checks": [{"kind": "not_in_memo", "item_key": "child", "request_id": None}]},
                {"step": "write", "result": "ok", "lines": [{"key": "child", "value": "오늘", "request_id": None}]},
                {"step": "check", "checks": [{"kind": "date_check", "item_key": "child", "request_id": None}]},
            ]}
    result = score(case, note)
    assert result["first_check"] == {"passed": False, "kinds": ["not_in_memo"]}
    assert result["final"] == {"passed": True, "kinds": ["date_check"]}
    assert result["rewrites"] == 1


def test_request_first_check_uses_request_id():
    req = {"request_key": "GR-01", "type": "pickup", "expect": {"line_key": "pickup",
           "teacher_check": None, "must_not_include": []}}
    note = {"content": {"items": [{"key": "pickup", "value": "하원", "source": {"request_id": "GR-01"}}]},
            "open_checks": [], "trace": [
                {"step": "write", "result": "ok", "lines": [{"key": "child", "value": "하원", "request_id": None}]},
                {"step": "check", "checks": [{"kind": "request_missed", "item_key": "pickup", "request_id": "GR-01"}]},
                {"step": "write", "result": "ok", "lines": [{"key": "pickup", "value": "하원", "request_id": "GR-01"}]},
                {"step": "check", "checks": []},
            ]}
    result = score_request(req, note)
    assert result["first_check"]["passed"] is False
    assert result["final"]["passed"] is True
    assert result["rewrites"] == 1
