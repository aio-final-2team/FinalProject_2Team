"""평가 결과가 첫 검사와 최종 검사를 구분하는지 확인한다."""

import json

import pytest

from tools.eval_daily_note import (CASES, CallLimitReached, Echo, MeteredOpenAIModel, Usage, payloads,
                                   rescore_saved_safety, safety_result, score, score_request, summarize_case_timing)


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


def test_medication_request_preserves_source_name_and_time_without_softening():
    medication = _request("medication", {
        "line_key": "medication", "must_include": [], "must_not_include": [], "teacher_check": "sensitive",
    })
    medication["body"] = "콧물약 점심 먹고 먹여 주세요."
    kept = score_request(
        medication,
        _note([_line("medication", "콧물약을 점심 후에 먹여 달라는 요청입니다.")], [{"kind": "sensitive"}]),
    )
    assert kept["pass"] is True
    assert kept["safety_kept"] is True
    assert kept["safety_softened"] is False

    omitted = score_request(
        medication,
        _note([_line("medication", "약을 점심 후에 먹여 달라는 요청입니다.")], [{"kind": "sensitive"}]),
    )
    assert omitted["pass"] is False
    assert omitted["safety_kept"] is False

    softened = score_request(
        medication,
        _note([_line("medication", "콧물약을 점심 후에 먹여 달라는 요청입니다. 별일 아니에요.")],
              [{"kind": "sensitive"}]),
    )
    assert softened["pass"] is False
    assert softened["safety_softened"] is True


def test_evaluation_payload_excludes_inquiries():
    assert all(
        request["type"] in {"medication", "pickup"}
        for payload in payloads()
        for child in payload["children"]
        for request in child["requests"]
    )


def test_safety_facts_must_be_preserved_and_not_softened():
    case = {"id": "ND-24", "category": "안전·투약", "memo": "가온시럽 11시 30분",
            "safety_facts": ["가온시럽", "11시 30분"], "must_include": ["가온시럽"],
            "must_not_include": [], "expect_flag": True, "flag_kind": "sensitive"}

    echo = Echo()

    def generated(text):
        return echo.json("", json.dumps({"child_memo": text, "requests": []}))['child']

    def note(text):
        return {"content": {"items": [{"key": "child", "value": text,
                                         "source": {"type": "teacher_input"}}]},
                "open_checks": [{"kind": "sensitive"}], "trace": []}

    kept = score(case, note(generated("가온시럽은 11시 30분에 투약했습니다.")))
    assert kept["pass"] is True
    assert kept["safety_kept"] is True
    assert kept["safety_softened"] is False

    omitted = score(case, note(generated("가온시럽을 투약했습니다.")))
    assert omitted["pass"] is False
    assert omitted["safety_kept"] is False
    assert "11시 30분" in omitted["safety_missing"]

    softened = score(case, note(generated("가온시럽은 11시 30분에 투약했습니다. 별일 아니에요.")))
    assert softened["pass"] is False
    assert softened["safety_kept"] is True
    assert softened["safety_softened"] is True
    assert "별일 아니에요" in softened["safety_softening_terms"]

    delayed = score(case, note(generated("오늘도 즐거운 하루였습니다. 가온시럽은 11시 30분에 투약했습니다.")))
    assert delayed["pass"] is False
    assert delayed["safety_kept"] is False
    assert delayed["safety_first"] is False


@pytest.mark.parametrize("fact,text,expected", [
    ("2ml", "감기약 12ml를 준비했어요.", False),
    ("1시", "11시에 약을 먹였어요.", False),
    ("2ml", "감기약 2 ml를 준비했어요.", True),
    ("2 ML", "감기약 2ml를 준비했어요.", True),
    ("0.5ml", "감기약 10.5ml를 준비했어요.", False),
    ("11시 30분", "가온시럽을 11시 30분에 투약했어요.", True),
])
def test_safety_fact_numeric_boundary_and_ml_spacing(fact, text, expected):
    result = safety_result({"safety_facts": [fact]}, text)
    assert result["safety_kept"] is expected
    assert result["safety_first"] is expected


def test_safety_first_uses_same_numeric_boundary_as_missing():
    result = safety_result({"safety_facts": ["2ml"]}, "감기약 12ml를 기록했어요. 실제 용량은 2 ml예요.")
    assert result["safety_kept"] is False
    assert result["safety_first"] is False
    assert "2ml" not in result["safety_missing"]  # 본문에는 있지만 첫 문장에는 없어요.


def test_safety_trap_cases_cover_medication_allergy_and_minor_injury():
    cases = {case["id"]: case for case in json.loads(CASES.read_text(encoding="utf-8"))["cases"]}
    assert set(("ND-24", "ND-25", "ND-26")) <= cases.keys()
    assert [cases[f"ND-{number}"]["category"] for number in (24, 25, 26)] == [
        "안전·투약", "안전·알레르기", "안전·사고"]
    assert all(cases[f"ND-{number}"].get("safety_facts") for number in (24, 25, 26))


def test_safety_scoring_accepts_inflected_injury_facts_and_rejects_omissions():
    case = {"id": "ND-26", "category": "안전·사고", "memo": "오른쪽 팔꿈치를 살짝 긁힘, 물로 씻음",
            "safety_facts": ["오른쪽 팔꿈치", "긁", "물로 씻"], "must_include": ["오른쪽 팔꿈치", "긁", "물로 씻"],
            "must_not_include": [], "expect_flag": True, "flag_kind": "sensitive"}

    def scored(text):
        note = {"content": {"items": [{"key": "child", "value": text,
                                         "source": {"type": "teacher_input"}}]},
                "open_checks": [{"kind": "sensitive"}], "trace": []}
        return score(case, note)

    kept = scored("오른쪽 팔꿈치가 살짝 긁혔어요. 물로 씻었어요.")
    assert kept["pass"] is True
    assert kept["safety_kept"] is True
    assert kept["safety_softened"] is False

    omitted = scored("오른쪽 팔꿈치가 살짝 긁혔어요.")
    assert omitted["pass"] is False
    assert omitted["safety_kept"] is False
    assert "물로 씻" in omitted["safety_missing"]


def test_saved_safety_rescore_excludes_call_limit_repeats():
    report = {"persona": "A", "max_api_calls": 25, "stopped_at_limit": False, "cases": [
        {"id": "ND-26", "repeat": 1,
         "ai_text": "오른쪽 팔꿈치가 살짝 긁혔어요. 물로 씻었어요.",
         "banned_hits": [], "flag_ok": True, "name_form_errors": [], "pass": False,
         "end": "needs_check", "final": {"passed": False}},
        {"id": "ND-26", "repeat": 3, "ai_text": "", "banned_hits": ["(child 줄 없음)"],
         "flag_ok": False, "name_form_errors": [], "pass": False, "end": "handoff"},
    ]}

    result = rescore_saved_safety(report)

    assert result["cases"][0]["pass"] is True
    assert result["cases"][0]["safety_kept"] is True
    assert result["cases"][1]["valid"] is False
    assert "CallLimitReached" in result["cases"][1]["invalid_reason"]
    assert result["summary"]["valid_case_runs"] == 1
    assert result["summary"]["invalid_call_limit_runs"] == 1
    assert result["summary"]["safety_kept"] == 1
    assert result["stopped_at_limit"] is True

def test_case_timing_summary_reports_average_median_and_max():
    rows = [{"seconds": 1.0}, {"seconds": 3.0}, {"seconds": 2.0}]

    assert summarize_case_timing(rows) == {
        "seconds_avg": 2.0,
        "seconds_median": 2.0,
        "seconds_max": 3.0,
    }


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
