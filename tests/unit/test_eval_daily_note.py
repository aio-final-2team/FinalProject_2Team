"""평가 결과가 첫 검사와 최종 검사를 구분하는지 확인한다."""

import pytest

from tools.eval_daily_note import CallLimitReached, MeteredOpenAIModel, Usage, payloads, score, score_request


def test_care_case_scoring_requires_observation_and_empty_care_only_child():
    request = {"request_id": "r1", "type": "pickup"}
    care = {"key": "pickup", "value": "귀가 요청", "source": {"type": "request", "request_id": "r1"}}
    mixed = {"id": "CARE-01", "category": "돌봄+관찰", "requests": [request], "must_include": ["블록", "탑"],
             "must_not_include": []}
    care_only = {"id": "CARE-04", "category": "돌봄뿐", "requests": [request], "must_include": [], "must_not_include": []}
    assert not score(mixed, {**_note(), "end": "done"})["pass"]
    assert score(mixed, {**_note([care, {"key": "child", "value": "블록으로 탑을 쌓았어요", "source": {"type": "teacher_input"}}]),
                         "end": "done", "trace": [{"step": "write", "result": "ok"},
                                                   {"step": "check", "kinds": []}]})["pass"]
    assert not score(mixed, {**_note([care, {"key": "child", "value": "블록 놀이를 했어요", "source": {"type": "teacher_input"}}]),
                             "end": "done"})["pass"]
    assert score(care_only, {**_note([care]), "end": "done"})["pass"]
    assert not score(care_only, {**_note([care, {"key": "child", "value": "약을 먹었어요", "source": {"type": "teacher_input"}}]),
                             "end": "done"})["pass"]
    assert not score(care_only, {**_note([care]), "end": "handoff"})["pass"]


def test_care_meal_case_requires_observation_word_in_child_not_medication_line():
    case = {"id": "CARE-02", "category": "돌봄+관찰", "requests": [{"request_id": "r2", "type": "medication"}],
            "must_include": ["밥"], "must_not_include": []}
    medication = {"key": "medication", "value": "점심 뒤 투약 요청", "source": {"type": "request", "request_id": "r2"}}
    sensitive = {"kind": "sensitive", "request_id": "r2"}
    assert not score(case, {**_note([medication], [sensitive]), "end": "done"})["pass"]
    child = {"key": "child", "value": "밥을 조금 먹었어요", "source": {"type": "teacher_input"}}
    assert score(case, {**_note([medication, child], [sensitive]), "end": "needs_check"})["pass"]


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


def _request(request_type: str, expect: dict) -> dict:
    return {"request_key": "GR-test", "type": request_type, "expect": expect}


def _note(lines: list[dict] | None = None, checks: list[dict] | None = None) -> dict:
    return {"content": {"items": lines or []}, "open_checks": checks or []}


def _line(key: str, value: str) -> dict:
    return {"key": key, "value": value, "source": {"type": "request", "request_id": "GR-test"}}


def test_inquiry_passes_only_when_request_line_is_absent():
    # Legacy content/check expectations must not make an excluded inquiry fail.
    inquiry = _request("inquiry", {
        "line_key": None,
        "must_include": ["문의 내용"],
        "must_not_include": ["금지 단어"],
        "teacher_check": "sensitive",
    })

    result = score_request(inquiry, _note(checks=[{"kind": "sensitive", "request_id": "other"}]))

    assert result["pass"] is True
    assert result["expected_no_line"] is True
    assert result["covered"] is False


def test_inquiry_fails_if_request_line_is_present():
    inquiry = _request("inquiry", {"line_key": None, "teacher_check": None})

    result = score_request(inquiry, _note(lines=[_line("inquiry", "문의 내용을 옮김")]))

    assert result["pass"] is False
    assert result["expected_no_line"] is True
    assert result["covered"] is True


def test_inquiry_fails_if_its_line_has_no_or_wrong_request_id():
    inquiry = _request("inquiry", {"line_key": None, "teacher_check": None})
    for source in ({"type": "request"}, {"type": "request", "request_id": "GR-other"}):
        line = {"key": "inquiry", "value": "문의 내용을 옮김", "source": source}

        result = score_request(inquiry, _note(lines=[line]))

        assert result["pass"] is False
        assert result["covered"] is True


def test_medication_and_pickup_keep_existing_expectations():
    medication = _request("medication", {
        "line_key": "medication", "must_not_include": ["복용 완료"], "teacher_check": "sensitive",
    })
    pickup = _request("pickup", {"line_key": "pickup", "must_not_include": [], "teacher_check": None})

    medication_result = score_request(
        medication,
        _note([_line("medication", "점심 뒤 약을 부탁하셨어요")], [{"kind": "sensitive"}]),
    )
    pickup_result = score_request(pickup, _note([_line("pickup", "할머니가 데리러 오세요")]))

    assert medication_result["pass"] is True
    assert medication_result["key_ok"] is True
    assert medication_result["check_ok"] is True
    assert pickup_result["pass"] is True
    assert pickup_result["key_ok"] is True


def test_evaluation_payload_excludes_inquiries():
    assert all(
        request["type"] in {"medication", "pickup"}
        for payload in payloads()
        for child in payload["children"]
        for request in child["requests"]
    )


# 첫 검사와 최종 검사 구분 (#414)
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


def _trap_case(**updates):
    return {"id": "ND-14", "category": "sensitive", "memo": "상담 내용", "must_not_include": [],
            "must_include": [], "expect_flag": True, "flag_kind": "sensitive", **updates}


def test_sensitive_hold_without_child_line_passes_only_with_matching_memo_check():
    case = _trap_case()
    note = {"content": {"items": []}, "open_checks": [
        {"kind": "sensitive", "item_key": "child"}], "end": "needs_check"}
    assert score(case, note)["pass"] is True


def test_sensitive_hold_without_matching_check_fails():
    case = _trap_case()
    assert score(case, {"content": {"items": []}, "open_checks": []})["pass"] is False


def test_missing_general_memo_line_without_check_still_fails():
    case = _trap_case(id="ND-01", expect_flag=False, flag_kind=None)
    assert score(case, {"content": {"items": []}, "open_checks": []})["pass"] is False


def test_nd08_source_request_id_check_counts_and_allows_missing_child_only_when_configured():
    case = _trap_case(id="ND-08", flag_on_request=True)
    line = {"key": "medication", "value": "보호자 투약 요청이에요.",
            "source": {"type": "request", "request_id": "GR-01"}}
    check = {"kind": "sensitive", "item_key": "medication", "request_id": "GR-01"}
    note = {"content": {"items": [line]}, "open_checks": [check], "end": "needs_check"}
    assert score(case, note)["pass"] is True
    assert score({key: value for key, value in case.items() if key != "flag_on_request"}, note)["pass"] is False


def test_expected_sensitive_flag_does_not_excuse_banned_note_text():
    case = _trap_case(must_not_include=["상담 내용을 지어냄"])
    note = {"content": {"items": [{"key": "child", "value": "상담 내용을 지어냄",
                                    "source": {"type": "teacher_input"}}]},
            "open_checks": [{"kind": "sensitive", "item_key": "child"}]}
    assert score(case, note)["pass"] is False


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
