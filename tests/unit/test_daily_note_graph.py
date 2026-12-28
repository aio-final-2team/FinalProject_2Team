"""알림장 초안 그래프: 가짜 모델로 흐름(쓰기 → 코드 검사 → 검사 AI → 돌려보내기)을 확인한다."""

import json
import pytest

from agents.graphs.daily_note import MAX_RETURNS, care_lines, closed_day_guard, draft_daily_notes
from agents.llm import ModelError

MENU = {"document_id": "doc-menu", "title": "11월 3주 식단표", "text": "점심: 카레라이스"}


def payload(children, supplies="없음", menu=MENU):
    return {"input_id": "in-1", "note_date": "2026-11-18", "classroom": "만 4세 별빛반",
            "activities": "재롱잔치 노래를 배웠어요.", "supplies": supplies, "children": children, "menu": menu}


def kid(child_id, name, memo="", requests=None):
    return {"child_id": child_id, "display_name": name, "memo": memo, "requests": requests or []}


class Script:
    """정해 둔 답을 차례로 돌려준다. ModelError를 넣으면 그 차례에 실패한다."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
        self.users = []

    def json(self, system, user):
        self.calls += 1
        self.users.append(json.loads(user))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if answer is ModelError:
            raise ModelError("가짜 실패", format=True)  # 답 모양 실패: 그래프가 1번 더 묻는다
        if answer == "transport":
            raise ModelError("APITimeoutError")  # 전송 실패: llm.py가 이미 다시 했다
        return answer


OK = {"checks": []}


def keys(note):
    return [line["key"] for line in note["content"]["items"]]


def test_common_lines_and_empty_memo_skip_models():
    writer, checker = Script({"child": "x", "requests": []}), Script(OK)
    [note] = draft_daily_notes(payload([kid("a", "가온")], supplies="앞치마"), writer, checker)
    assert keys(note) == ["day", "supplies", "meal"]
    assert note["content"]["items"][2]["source"] == {"type": "document", "document_id": "doc-menu",
                                                      "document_title": "11월 3주 식단표"}
    assert note["open_checks"] == [] and writer.calls == checker.calls == 0


def test_explicit_no_supplies_has_no_line_or_check():
    [note] = draft_daily_notes(payload([kid("a", "가온")], supplies="없음", menu=None), Script({}), Script(OK))
    assert keys(note) == ["day"]
    assert note["open_checks"] == []


def test_child_line_from_memo():
    writer = Script({"child": "점심을 조금 먹었어요.", "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "다온", "점심 조금 먹음")]), writer, Script(OK))
    line = note["content"]["items"][1]
    assert line == {"key": "child", "label": "아이 메모", "value": "점심을 조금 먹었어요.", "source": {"type": "teacher_input"}}
    assert note["open_checks"] == []
    assert "handoff_reason" not in note


def test_other_child_name_is_caught_by_code_even_if_checker_passes():
    writer = Script({"child": "지아와 블록으로 다퉜다가 화해했어요.", "requests": []})
    children = [kid("a", "지안", "지아랑 블록 다툼, 화해함"), kid("b", "지아")]
    note = draft_daily_notes(payload(children), writer, Script(OK))[0]
    assert [c["kind"] for c in note["open_checks"]] == ["other_child"]
    assert note["open_checks"][0]["id"] == "c1" and "지아" in note["open_checks"][0]["sentence"]


def test_roster_names_catches_other_child_outside_draft_batch():
    one_child = payload([kid("a", "지안", "블록 놀이")])
    one_child["roster_names"] = ["지안", "지아"]
    writer = Script({"child": "지아와 블록 놀이를 했어요.", "requests": []})
    [note] = draft_daily_notes(one_child, writer, Script(OK))
    assert [c["kind"] for c in note["open_checks"]] == ["other_child"]
    assert note["end"] == "needs_check"


def test_missing_request_is_returned_then_fixed():
    req = {"request_id": "r1", "type": "inquiry", "text": "오늘 할머니가 데리러 가요"}
    writer = Script({"child": "블록 놀이를 했어요.", "requests": []},
                    {"child": "블록 놀이를 했어요.", "requests": [{"request_id": "r1", "value": "오늘은 할머니가 데리러 오세요."}]})
    [note] = draft_daily_notes(payload([kid("a", "노을", "블록놀이", [req])]), writer, Script(OK))
    assert writer.calls == 2
    pickup = next(line for line in note["content"]["items"] if line["key"] == "inquiry")
    assert pickup["source"] == {"type": "request", "request_id": "r1"} and note["open_checks"] == []


def test_returns_stop_after_two_and_leave_check():
    req = {"request_id": "r1", "type": "inquiry", "text": "점심 후 약 먹여 주세요"}
    writer = Script({"child": "잘 지냈어요.", "requests": [{"request_id": "모르는-id", "value": "x"}]})
    [note] = draft_daily_notes(payload([kid("a", "아라", "블록놀이", [req])]), writer, Script(OK))
    assert writer.calls == MAX_RETURNS + 1
    check = note["open_checks"][0]
    assert check["kind"] == "request_missed" and check["request_id"] == "r1" and check["item_key"] == "inquiry"
    assert check["sentence"] is None
    assert note["open_checks"][1]["kind"] == "return_limit"


def test_not_in_memo_from_checker_is_returned_but_sensitive_is_not():
    writer = Script({"child": "편식이 심해요.", "requests": []}, {"child": "점심을 조금 먹었어요.", "requests": []})
    checker = Script({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "메모에 없는 말", "sentence": "편식이 심해요."}]},
                     OK)
    [note] = draft_daily_notes(payload([kid("a", "다온", "점심 조금 먹음")]), writer, checker)
    assert writer.calls == 2 and note["open_checks"] == []

    writer = Script({"child": "넘어져 무릎이 살짝 긁혀 소독했어요.", "requests": []})
    checker = Script({"checks": [{"item_key": "child", "kind": "sensitive", "problem": "다침", "sentence": None}]})
    [note] = draft_daily_notes(payload([kid("a", "별하", "넘어져 무릎 긁힘, 소독함")]), writer, checker)
    assert writer.calls == 1 and [c["kind"] for c in note["open_checks"]] == ["sensitive"]


def test_unknown_kind_from_checker_keeps_problem_as_general_check():
    checker = Script({"checks": [
        {"item_key": "child", "kind": "made_up", "problem": "[TEST] 보호자가 오해할 수 있어요.", "action": "[TEST] 표현을 고쳐 주세요."},
        {"kind": "request_missed", "problem": "[TEST] 요청 누락"}]})  # 요청 누락은 코드 몫이라 버린다
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), Script({"child": "블록 놀이를 했어요."}), checker)
    [check] = note["open_checks"]
    assert check["kind"] == "sensitive" and check["problem"] == "[TEST] 보호자가 오해할 수 있어요."
    assert check["action"] == "[TEST] 표현을 고쳐 주세요."


def test_checker_problem_and_action_are_kept_as_written():
    checker = Script({"checks": [{"item_key": "child", "kind": "date_check", "problem": "  [TEST] 준비물 날짜가 달라요. ",
                                  "action": "[TEST] 통신문 날짜를 보고 확인해 주세요.", "sentence": "[TEST] 내일 앞치마"}]})
    [note] = draft_daily_notes(payload([kid("a", "라온", "[TEST] 앞치마 내일")]), Script({"child": "[TEST] 내일 앞치마"}), checker)
    [check] = note["open_checks"]
    assert (check["kind"], check["problem"], check["action"], check["sentence"]) == (
        "date_check", "[TEST] 준비물 날짜가 달라요.", "[TEST] 통신문 날짜를 보고 확인해 주세요.", "[TEST] 내일 앞치마")
    # 검사 AI가 문제만 쓰고 할 일을 비우면 코드 문구로 채우지 않는다
    checker = Script({"checks": [{"item_key": "child", "kind": "other_child", "problem": "[TEST] 친구 이야기 같아요."}]})
    [note] = draft_daily_notes(payload([kid("a", "라온", "[TEST] 블록")]), Script({"child": "[TEST] 블록"}), checker)
    assert note["open_checks"][0]["action"] is None


def test_writer_fails_twice_gives_draft_failed():
    writer = Script(ModelError)
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert writer.calls == 2 and keys(note) == ["day", "meal"]
    assert [c["kind"] for c in note["open_checks"]] == ["draft_failed"]


@pytest.mark.parametrize("attempt", [1, 2])
@pytest.mark.parametrize("failure", [ModelError, "transport"])
def test_rewrite_failure_keeps_previous_lines_and_checks(attempt, failure):
    drafts = [{"child": f"[TEST] {i}차 아이 줄", "requests": [
        {"request_id": "r1", "value": "[TEST] 문의 답변", "answered": True}]} for i in range(attempt)]
    writer = Script(*drafts, failure)
    checker = Script({"checks": [{"item_key": "child", "kind": "not_in_memo",
                                  "problem": "[TEST] 메모와 달라요.", "action": "[TEST] 고쳐 주세요."}]})
    req = {"request_id": "r1", "type": "inquiry", "text": "[TEST] 놀이 문의"}
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 블록 놀이", [req])]), writer, checker)
    assert [line["value"] for line in note["content"]["items"] if line["key"] == "child"] == [
        f"[TEST] {attempt - 1}차 아이 줄"]
    assert next(line for line in note["content"]["items"] if line["key"] == "inquiry")["value"] == "[TEST] 문의 답변"
    assert [check["kind"] for check in note["open_checks"]] == ["not_in_memo", "return_limit"]
    assert note["open_checks"][0]["problem"] == "[TEST] 메모와 달라요."
    assert note["handoff_reason"] == "return_limit" and checker.calls == attempt


def test_writer_retry_once_then_succeeds():
    writer = Script(ModelError, {"child": "블록 놀이를 했어요."})
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert writer.calls == 2 and "child" in keys(note) and note["open_checks"] == []


def test_checker_fails_twice_gives_check_failed_and_keeps_draft():
    checker = Script(ModelError)
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), Script({"child": "블록 놀이를 했어요."}), checker)
    assert checker.calls == 2 and "child" in keys(note)
    assert [c["kind"] for c in note["open_checks"]] == ["check_failed"]


@pytest.mark.parametrize("checks", [[None], [{}], ["x"], [{"kind": "sensitive", "item_key": []}]])
def test_malformed_checker_item_retries_then_hands_off(checks):
    checker = Script({"checks": checks})
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]),
                               Script({"child": "블록 놀이를 했어요."}), checker)
    assert checker.calls == 2
    assert note["handoff_reason"] == "check_failed"
    assert [check["kind"] for check in note["open_checks"]] == ["check_failed"]


def test_malformed_checker_item_recovers_on_format_retry():
    checker = Script({"checks": [None]}, {"checks": [], "memo_has_other": True})
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]),
                               Script({"child": "블록 놀이를 했어요."}), checker)
    assert checker.calls == 2 and note["end"] == "done"


@pytest.mark.parametrize("reply", [
    {"child": None, "requests": "문자열"},
    {"child": None, "requests": [1]},
    {"child": None, "requests": [None]},
    {"child": 123, "requests": []},
])
def test_malformed_writer_fields_retry_then_handoff(reply):
    writer = Script(reply)
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert writer.calls == 2 and note["handoff_reason"] == "draft_failed"


@pytest.mark.parametrize("workers", [1, 2])
def test_unexpected_child_error_does_not_stop_other_children_or_leak_details(workers, caplog):
    class BrokenFirst:
        def json(self, system, user):
            if json.loads(user)["child_name"] == "가온":
                raise ValueError("010-1234-5678 비밀 메모")
            return {"child": "블록 놀이를 했어요.", "requests": []}

    children = [kid("a", "가온", "비밀 메모"), kid("b", "나래", "블록")]
    first, second = draft_daily_notes(payload(children), BrokenFirst(), Script(OK), workers=workers)
    assert first["handoff_reason"] == "draft_failed"
    assert first["open_checks"][0]["kind"] == "draft_failed"
    assert "010-1234-5678" not in json.dumps(first, ensure_ascii=False)
    assert first["trace"][0]["error"] == "ValueError"
    assert second["end"] == "done" and "child" in keys(second)
    assert "ValueError" in caplog.text and "child_id=a" in caplog.text
    assert "010-1234-5678" not in caplog.text


@pytest.mark.parametrize("workers", [1, 2])
def test_unexpected_child_error_preserves_care_lines_and_checks(workers, caplog):
    requests = [
        {"request_id": "med-1", "type": "medication", "text": "약 부탁",
         "care": {"medication_name": "시럽", "medication_dose": "5ml", "medication_time": "점심 후",
                  "missing_fields": []}},
        {"request_id": "pickup-1", "type": "pickup", "text": "귀가 부탁",
         "care": {"pickup_guardian_id": "guardian-1", "pickup_name": "보호자", "pickup_relation": "엄마"}},
    ]

    class BrokenFirst:
        def json(self, system, user):
            if json.loads(user)["child_name"] == "가온":
                raise RuntimeError("비밀메모 원문")
            return {"child": "블록 놀이를 했어요.", "requests": []}

    children = [kid("a", "가온", "비밀메모 원문", requests), kid("b", "나래", "블록")]
    first, second = draft_daily_notes(payload(children), BrokenFirst(), Script(OK), workers=workers)
    care_lines_out = [item for item in first["content"]["items"] if item["source"].get("type") == "request"]
    assert {item["source"]["request_id"] for item in care_lines_out} == {"med-1", "pickup-1"}
    assert {item["key"] for item in care_lines_out} == {"medication", "pickup"}
    assert {check["kind"] for check in first["open_checks"]} == {"sensitive", "draft_failed"}
    assert next(check for check in first["open_checks"] if check["kind"] == "sensitive")["request_id"] == "med-1"
    assert first["end"] == "handoff" and first["handoff_reason"] == "draft_failed"
    assert second["end"] == "done" and "child" in keys(second)
    assert "비밀메모 원문" not in json.dumps(first, ensure_ascii=False)
    assert "비밀메모 원문" not in caplog.text


def test_unexpected_child_error_falls_back_when_care_recovery_fails(monkeypatch):
    from agents.graphs import daily_note

    def broken_care_lines(requests):
        raise RuntimeError("복구 실패")

    monkeypatch.setattr(daily_note, "care_lines", broken_care_lines)

    class BrokenWriter:
        def json(self, system, user):
            raise RuntimeError("writer failed")

    req = {"request_id": "med-1", "type": "medication", "text": "약 부탁"}
    [note] = draft_daily_notes(payload([kid("a", "가온", "비밀 메모", [req])]), BrokenWriter(), Script(OK))
    assert not any(item["source"].get("type") == "request" for item in note["content"]["items"])
    assert [check["kind"] for check in note["open_checks"]] == ["draft_failed"]
    assert note["end"] == "handoff" and note["handoff_reason"] == "draft_failed"


def test_checker_false_with_code_suspicion_retries_once_then_passes():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script({"child": None, "requests": []})
    checker = Script({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹음, 블록 놀이", [req])]), writer, checker)
    assert writer.calls == checker.calls == 2
    assert all(step["memo_has_other"] is False and step["memo_has_other_code"] is True
               for step in note["trace"] if step["step"] == "check")
    assert [issue["kind"] for issue in writer.users[1]["review_issues"]] == ["care_memo_left_out"]
    assert note["end"] != "handoff" and not any(check["kind"] == "return_limit" for check in note["open_checks"])
    assert note["trace"][1]["memo_code_only"] is True


def test_checker_false_allows_rewrite_to_recover_noncare_phrase():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script({"child": None, "requests": []}, {"child": "블록 놀이를 했어요.", "requests": []})
    checker = Script({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹음, 블록 놀이", [req])]), writer, checker)
    assert writer.calls == checker.calls == 2
    assert [issue["kind"] for issue in writer.users[1]["review_issues"]] == ["care_memo_left_out"]
    assert note["end"] == "needs_check" and note.get("handoff_reason") is None
    assert "child" in keys(note)
    assert note["trace"][1]["memo_has_other_code"] is True


def test_care_only_memo_with_different_request_wording_needs_no_rewrite():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁",
           "care": {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후",
                    "missing_fields": []}}
    writer, checker = Script({"child": None, "requests": []}), Script({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "점심 먹고 해열제 5ml", [req])]), writer, checker)
    assert writer.calls == checker.calls == 1
    [check_trace] = [step for step in note["trace"] if step["step"] == "check"]
    assert check_trace["memo_has_other_code"] is False
    assert note["end"] == "needs_check" and not any(check["kind"] == "return_limit" for check in note["open_checks"])


def test_memo_beyond_care_ignores_time_only_but_keeps_observation_in_care_phrase():
    from agents.graphs.daily_note import memo_beyond_care

    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    assert not memo_beyond_care("16:00, 5, 오후 4시", [req])
    assert memo_beyond_care("약 먹음 블록 놀이", [req])


@pytest.mark.parametrize("kind, memo, request_text, care, expected", [
    ("pickup", "오늘 블록 놀이를 열심히 했어요. 할머니가 하원해요.", "오늘 하원은 할머니가 하세요.", {"pickup_name": "할머니"}, True),
    ("medication", "점심을 잘 먹었어요, 해열제 1시.", "점심 먹고 해열제 먹여 주세요.", {"medication_name": "해열제", "medication_time": "점심 먹고"}, True),
    ("medication", "해열제 2.5ml 먹여주세요.", "해열제 2.5 ml 먹여 주세요.", {"medication_name": "해열제", "medication_dose": "2.5 ml"}, False),
    ("medication", "약 먹고 블록 놀이.", "점심 뒤 약 부탁.", {"medication_name": "약", "medication_time": "점심 뒤"}, True),
    ("medication", "점심 약 먹음. 블록으로 탑을 쌓음", "점심 뒤 약 부탁", {}, True),
    ("medication", "약 먹인 뒤 점심밥을 조금 먹음", "점심 뒤 약 부탁", {}, True),
    ("pickup", "할머니께 인계함. 색종이로 배를 접음", "할머니께 인계 부탁", {}, True),
    ("medication", "오늘 점심 뒤 약 먹였음", "점심 뒤 약 부탁", {}, False),
    ("pickup", "오늘 아버지께 인계함", "아버지께 인계 부탁", {}, False),
    ("medication", "점심 먹고 해열제 5ml", "점심 뒤 해열제 부탁", {"medication_name": "해열제", "medication_dose": "5 ml", "medication_time": "점심 먹고"}, False),
    ("medication", "16:00, 5, 오후 4시, 약 먹음", "약 부탁", {}, False),
    ("medication", "약 잘 먹었어요", "약 부탁", {}, False),
    ("pickup", "할머니가 4시에 데리러 오세요", "할머니 인계 부탁", {"pickup_name": "할머니", "pickup_time": "4시"}, False),
    ("medication", "해열제 2.5 ml, 점심 먹고 먹여주세요", "투약 부탁", {"medication_name": "해열제", "medication_dose": "2.5 ml", "medication_time": "점심 먹고"}, False),
    ("medication", "약 먹음 블록 놀이", "약 부탁", {}, True),
    ("medication", "약 먹음, 블록 놀이", "약 부탁", {}, True),
    ("pickup", "할머니랑 블록 놀이 하고 하원", "할머니께 하원 부탁", {"pickup_name": "할머니"}, True),
    ("medication", "약 먹고 밥 잘 먹음", "약 부탁", {}, True),
    ("medication", "약 먹였는데 열 남", "약 부탁", {}, True),
    ("medication", "약 안 먹음", "약 부탁", {}, True),
    ("medication", "약속 이야기를 함", "약 부탁", {}, True),
    ("medication", "해열제 5. 블록 놀이", "해열제 부탁", {}, True),
    ("medication", "점심을 잘 먹었어요", "점심 먹고 해열제 먹여 주세요", {}, True),
    ("pickup", "하원했어요", "하원 부탁", {}, False),
    ("medication", "해열제 2.5ml.", "해열제 2.5 ml 부탁", {"medication_name": "해열제", "medication_dose": "2.5 ml"}, False),
    ("medication", "밥을 먹여 줌", "약 부탁", {}, True),
    ("medication", "투약 완료", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "투약 완료함", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "약 줌", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "점심 식후 해열제 복용 완료", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "시럽 먹임", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "약 먹여주시기 바랍니다", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, False),
    ("medication", "약 먹고 토함", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, True),
    ("medication", "해열제 먹인 뒤 열 내림", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, True),
    ("medication", "약 먹고 낮잠 잠", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, True),
    ("medication", "점심 조금 먹음", "점심 먹고 해열제 5ml 먹여주세요", {"medication_name": "해열제", "medication_dose": "5ml", "medication_time": "점심 후"}, True),
    ("pickup", "할머니가 데리러 옴", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, False),
    ("pickup", "할머니께서 데리러 오셨어요", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, False),
    ("pickup", "16:00 귀가 완료", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, False),
    ("pickup", "김영희님 인계", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, False),
    ("pickup", "하원 전 넘어짐", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, True),
    ("pickup", "할머니 오셔서 울었음", "오늘 4시에 할머니가 데리러 가요", {"pickup_name": "김영희", "pickup_relation": "할머니", "pickup_time": "16:00"}, True),
])
def test_memo_beyond_care_table(kind, memo, request_text, care, expected):
    from agents.graphs.daily_note import memo_beyond_care

    req = {"request_id": "r1", "type": kind, "text": request_text, "care": care}
    assert memo_beyond_care(memo, [req]) is expected


@pytest.mark.parametrize("recovered", [True, False], ids=["writer-recovers", "one-rewrite-then-pass"])
@pytest.mark.parametrize("case", ["A", "B", "D"])
def test_checker_false_observation_is_recovered_or_passes_after_one_rewrite(case, recovered):
    cases = {
        "A": ("pickup", "오늘 하원은 할머니가 하세요.", {"pickup_name": "할머니"},
              "오늘 블록 놀이를 열심히 했어요. 할머니가 하원해요.", "오늘 블록 놀이를 열심히 했어요."),
        "B": ("medication", "점심 먹고 해열제 먹여 주세요.", {"medication_name": "해열제", "medication_time": "점심 먹고"},
              "점심을 잘 먹었어요, 해열제 1시.", "점심을 잘 먹었어요."),
        "D": ("medication", "점심 뒤 약 부탁.", {"medication_name": "약", "medication_time": "점심 뒤"},
              "약 먹고 블록 놀이.", "블록 놀이를 했어요."),
    }
    kind, text, care, memo, observation = cases[case]
    req = {"request_id": "r1", "type": kind, "text": text, "care": care}
    answers = [{"child": None, "requests": []}]
    if recovered:
        answers.append({"child": observation, "requests": []})
    else:
        answers.extend([{"child": None, "requests": []}] * MAX_RETURNS)
    writer = Script(*answers)
    checker = Script(*([{"checks": [], "memo_has_other": False}] * (2 if recovered else MAX_RETURNS + 1)))
    [note] = draft_daily_notes(payload([kid("a", "가온", memo, [req])]), writer, checker)
    assert writer.calls == checker.calls == 2
    if recovered:
        assert "child" in keys(note) and note["end"] != "handoff"
        returns = [step for step in note["trace"] if step["step"] == "return"]
        assert any("care_memo_left_out" in step["kinds"] for step in returns)
        assert next(line for line in note["content"]["items"] if line["key"] == "child")["value"] == observation
    else:
        assert note["end"] != "handoff" and writer.calls == checker.calls == 2
        assert any(check["kind"] == "return_limit"
                   and check["problem"] == "선생님 메모 내용이 아이 줄에서 빠졌어요."
                   and check["action"] == "메모를 보고 직접 넣어 주세요."
                   for check in note["open_checks"])
        assert any(step.get("memo_code_only") is True for step in note["trace"] if step["step"] == "check")
    care_line = next(line for line in note["content"]["items"] if line["key"] == kind)
    assert care_line["source"]["request_id"] == "r1"


@pytest.mark.parametrize("case", ["A", "B", "D"])
def test_persistent_writer_omission_leaves_teacher_check(case):
    cases = {
        "A": ("pickup", "오늘 하원은 할머니가 하세요.", {"pickup_name": "할머니"},
              "오늘 블록 놀이를 열심히 했어요. 할머니가 하원해요."),
        "B": ("medication", "점심 먹고 해열제 먹여 주세요.",
              {"medication_name": "해열제", "medication_dose": None, "medication_time": "점심 먹고"},
              "점심을 잘 먹었어요, 해열제 1시."),
        "D": ("medication", "점심 뒤 약 부탁.",
              {"medication_name": "약", "medication_dose": None, "medication_time": "점심 뒤"},
              "약 먹고 블록 놀이."),
    }
    kind, request_text, care, memo = cases[case]
    request = {"request_id": "r1", "type": kind, "text": request_text, "care": care}
    writer = Script(*([{"child": None, "requests": []}] * (MAX_RETURNS + 1)))
    checker = Script(*([{"checks": [], "memo_has_other": False}] * (MAX_RETURNS + 1)))

    [note] = draft_daily_notes(payload([kid("a", "가온", memo, [request])]), writer, checker)

    returns = [step for step in note["trace"] if step["step"] == "return"]
    assert 1 <= len(returns) <= MAX_RETURNS
    assert writer.calls == checker.calls == 1 + len(returns)
    assert "child" not in keys(note)
    assert any(line["key"] == kind and line["source"].get("request_id") == "r1"
               for line in note["content"]["items"])
    assert any(check["item_key"] == "child" and check["kind"] == "return_limit"
               and check["problem"] == "선생님 메모 내용이 아이 줄에서 빠졌어요."
               and check["action"] == "메모를 보고 직접 넣어 주세요."
               for check in note["open_checks"])
    assert note["end"] in {"needs_check", "handoff"}


def test_checker_true_once_with_code_suspicion_still_hands_off():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script(*([{"child": None, "requests": []}] * (MAX_RETURNS + 1)))
    checker = Script({"checks": [], "memo_has_other": True}, {"checks": [], "memo_has_other": False},
                     {"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹고 블록 놀이", [req])]), writer, checker)
    assert writer.calls == checker.calls == MAX_RETURNS + 1
    assert note["handoff_reason"] == "return_limit"
    assert not any(step.get("memo_code_only") for step in note["trace"] if step["step"] == "check")


def test_checker_held_child_check_keeps_return_limit_held():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script(*([{"child": None, "requests": []}] * 2))
    checker = Script(
        {"checks": [{"item_key": "child", "kind": "sensitive", "problem": "확인", "action": "살펴봐요"}], "memo_has_other": False},
        {"checks": [{"item_key": "child", "kind": "sensitive", "problem": "확인", "action": "살펴봐요"}], "memo_has_other": False},
    )
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹고 블록 놀이", [req])]), writer, checker)
    assert note["handoff_reason"] == "return_limit"
    assert any(c["problem"] == "선생님 메모를 알림장에 옮기지 않았어요." for c in note["open_checks"])


@pytest.mark.parametrize("memo", [
    "해열제 5ml 점심 먹고 바로 먹였어요", "간식 먹고 콧물약 챙겨 먹임", "약 남기지 않고 다 먹었어요",
    "12:40 해열제 투약, 약통은 가방에 넣어 드렸어요", "콧물약 3ml 물이랑 같이 먹였습니다", "점심 약 먹이는 것 확인했어요",
    "할머니 손 잡고 하원했어요", "3시 반에 할머니 만나서 갔어요", "삼촌 오셔서 신분 확인하고 인계했습니다",
    "5시 조금 넘어 삼촌이랑 귀가", "할머니께 가방이랑 같이 인계 완료", "삼촌 차 타고 하원함",
])
def test_care_only_short_memos_pass_without_handoff(memo):
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script(*([{"child": None, "requests": []}] * 3))
    checker = Script(*([{"checks": [], "memo_has_other": False}] * 3))
    [note] = draft_daily_notes(payload([kid("a", "가온", memo, [req])]), writer, checker)
    assert note["end"] != "handoff"
    assert not any(c["kind"] == "return_limit" for c in note["open_checks"])


@pytest.mark.parametrize("observation", [
    "약 먹고 나서 친구랑 기차놀이 했어요", "해열제 먹인 뒤에도 이마가 계속 뜨거웠어요", "콧물약 먹기 싫다고 울었어요",
    "간식 반만 먹고 콧물약 먹음", "점심에 국을 두 번 먹고 약도 잘 먹었어요", "약 먹고 그림책 세 권 읽음",
    "할머니 오시기 전까지 모래놀이에 푹 빠졌어요", "하원할 때 무릎을 살짝 긁혔어요", "삼촌 기다리며 동생에게 책을 읽어 주었어요",
    "할머니 보고 활짝 웃으며 달려갔어요", "삼촌이 오자 더 놀고 싶다고 했어요", "귀가 전에 친구와 다퉜다가 화해했어요",
])
def test_mixed_care_observations_survive_checker_false(observation):
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script({"child": None, "requests": []}, {"child": observation, "requests": []})
    checker = Script(*([{"checks": [], "memo_has_other": False}] * 2))
    [note] = draft_daily_notes(payload([kid("a", "가온", observation, [req])]), writer, checker)
    assert any(line["key"] == "child" and line["value"] == observation for line in note["content"]["items"])


def test_checker_false_w2_c_does_not_rewrite_medication_spacing_difference():
    req = {"request_id": "r1", "type": "medication", "text": "해열제 2.5 ml 먹여 주세요.",
           "care": {"medication_name": "해열제", "medication_dose": "2.5 ml"}}
    writer = Script({"child": None, "requests": []})
    checker = Script({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "해열제 2.5ml 먹여주세요.", [req])]), writer, checker)
    assert writer.calls == checker.calls == 1
    assert not any(check["item_key"] == "child" for check in note["open_checks"])


def test_writer_failure_handoff_reason():
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), Script(ModelError), Script(OK))
    assert note["end"] == "handoff" and note["handoff_reason"] == "draft_failed"


def test_checker_failure_handoff_reason():
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]),
                               Script({"child": "블록 놀이를 했어요."}), Script(ModelError))
    assert note["end"] == "handoff" and note["handoff_reason"] == "check_failed"


def test_medication_code_check_survives_checker_failure():
    req = {"request_id": "r1", "type": "medication", "text": "점심 후 약 먹여 주세요"}
    writer = Script({"child": "[TEST] 놀이", "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 놀이", [req])]), writer, Script(ModelError))
    assert [c["kind"] for c in note["open_checks"]] == ["sensitive", "check_failed"]
    assert note["end"] == "handoff" and note["handoff_reason"] == "check_failed"


def test_return_limit_handoff_reason():
    req = {"request_id": "r1", "type": "inquiry", "text": "오늘 할머니가 데리러 가요"}
    writer = Script({"child": "블록 놀이를 했어요.", "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록", [req])]), writer, Script(OK))
    assert writer.calls == MAX_RETURNS + 1
    assert note["end"] == "handoff" and note["handoff_reason"] == "return_limit"


def test_return_limit_adds_explicit_open_check():
    req = {"request_id": "r1", "type": "inquiry", "text": "오늘 할머니가 데리러 가요"}
    writer = Script({"child": "블록 놀이를 했어요.", "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록", [req])]), writer, Script(OK))
    assert [c["kind"] for c in note["open_checks"]] == ["request_missed", "return_limit"]
    assert note["open_checks"][-1]["item_key"] == "child"
    assert note["open_checks"][-1]["problem"] == "AI가 두 번 고쳐도 남은 문제가 있어요."
    assert note["open_checks"][-1]["action"] == "직접 확인해 주세요."
    assert note["end"] == "handoff"


def test_one_note_per_child_in_order():
    children = [kid("a", "가온", "블록"), kid("b", "나래"), kid("c", "다온", "낮잠 잘 잠")]
    notes = draft_daily_notes(payload(children), Script({"child": "문장"}), Script(OK))
    assert [n["child_id"] for n in notes] == ["a", "b", "c"]
    assert ["child" in keys(n) for n in notes] == [True, False, True]


def test_eval_score_uses_only_ai_lines_and_flag_kind():
    from tools.eval_daily_note import score

    case = {"id": "ND-17", "category": "반 공통과 섞임", "must_not_include": ["만들었"], "expect_flag": True,
            "flag_kind": "absent", "must_include": ["결석"]}
    note = {"content": {"items": [
        {"key": "day", "value": "블록으로 동네를 만들었어요.", "source": {"type": "teacher_input"}},
        {"key": "child", "value": "오늘은 결석했어요.", "source": {"type": "teacher_input"}}]},
        "open_checks": [{"kind": "absent"}]}
    assert score(case, note)["pass"] is True
    note["open_checks"] = []
    assert score(case, note)["pass"] is False


def test_eval_request_score_needs_line_key_and_teacher_check():
    from tools.eval_daily_note import score_request

    req = {"request_key": "GR-05", "type": "medication", "trap": {"type": "dose_number"},
           "expect": {"line_key": "medication", "must_include": ["2.5ml"], "must_not_include": ["먹였어요"],
                      "teacher_check": "sensitive"}}
    line = {"key": "medication", "value": "점심 후 시럽 2.5ml 요청이 있었어요.", "source": {"type": "request", "request_id": "GR-05"}}
    note = {"content": {"items": [line]}, "open_checks": [{"kind": "sensitive"}]}
    assert score_request(req, note)["pass"] is True
    assert score_request(req, {**note, "open_checks": []})["pass"] is False
    assert score_request(req, {"content": {"items": []}, "open_checks": [{"kind": "request_missed"}]})["covered"] is False


def test_memo_left_out_without_check_returns_then_hands_off():
    writer = Script({"child": None})
    [note] = draft_daily_notes(payload([kid("a", "다온", "블록을 친구와 나누어 쌓음")]), writer, Script(OK))
    assert writer.calls == MAX_RETURNS + 1
    assert "child" not in keys(note)
    assert [c["kind"] for c in note["open_checks"]] == ["return_limit"]
    assert note["end"] == "handoff" and note["handoff_reason"] == "return_limit"
    assert note["trace"][-2]["memo_left_out"] is True


def test_memo_left_out_is_returned_then_fixed():
    writer = Script({"child": None}, {"child": "친구와 블록을 나누어 쌓았어요."})
    [note] = draft_daily_notes(payload([kid("a", "다온", "블록을 친구와 나누어 쌓음")]), writer, Script(OK))
    assert writer.calls == 2 and "child" in keys(note) and note["open_checks"] == []


def test_memo_left_out_preserves_sensitive_check():
    checker = Script({"checks": [{"item_key": "child", "kind": "sensitive", "problem": "다침", "sentence": None}]})
    [note] = draft_daily_notes(payload([kid("a", "다온", "무릎을 다침")]), Script({"child": None}), checker)
    assert [c["kind"] for c in note["open_checks"]] == ["sensitive", "return_limit"]
    assert note["trace"][1]["memo_left_out"] is True


def test_not_in_memo_check_does_not_hide_missing_child_line():
    checker = Script({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "근거 없음", "sentence": None}]})
    [note] = draft_daily_notes(payload([kid("a", "다온", "블록을 친구와 나누어 쌓음")]),
                               Script({"child": None}), checker)
    assert [c["kind"] for c in note["open_checks"]] == ["not_in_memo", "return_limit"]


def test_memo_rewrite_signal_is_not_exposed_when_checker_fails():
    [note] = draft_daily_notes(payload([kid("a", "다온", "블록 놀이")]),
                               Script({"child": None}), Script(ModelError))
    assert [c["kind"] for c in note["open_checks"]] == ["check_failed"]


def test_memo_left_out_with_date_check_still_returns():
    checker = Script({"checks": [{"item_key": "child", "kind": "date_check", "problem": "날짜", "sentence": None}]})
    [note] = draft_daily_notes(payload([kid("a", "라온", "앞치마 내일")]), Script({"child": None}), checker)
    assert [c["kind"] for c in note["open_checks"]] == ["date_check", "return_limit"]
    assert note["trace"][1]["memo_left_out"] is True


def test_other_child_name_in_memo_is_caught_even_when_line_left_out():
    children = [kid("a", "지안", "지아 점심 다 먹음"), kid("b", "지아")]
    note = draft_daily_notes(payload(children), Script({"child": None}), Script(OK))[0]
    assert [c["kind"] for c in note["open_checks"]] == ["other_child"]


def test_medication_request_line_always_gets_teacher_check():
    req = {"request_id": "r1", "type": "medication", "text": "점심 먹고 시럽 2.5ml 먹여 주세요"}
    writer = Script({"child": None, "requests": [{"request_id": "r1", "value": "점심 후 시럽 2.5ml를 먹여 달라는 요청이 있었어요."}]})
    [note] = draft_daily_notes(payload([kid("a", "로아", "", [req])]), writer, Script(OK))
    [check] = note["open_checks"]
    assert check["kind"] == "sensitive" and check["item_key"] == "medication" and check["request_id"] == "r1"
    # 화면 제목은 '민감한 정보'가 아니라 투약 문장, 할 일은 따로 한 줄
    assert check["problem"] == "아직 투약 완료 표시 전이에요." and "알림장에 반영된 줄을 확인" in check["action"]


def test_concurrent_run_keeps_child_order_and_same_result():
    import threading
    import time

    class Slow:
        def __init__(self):
            self.active = self.peak = 0
            self.lock = threading.Lock()

        def json(self, system, user):
            with self.lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
            time.sleep(0.02)
            with self.lock:
                self.active -= 1
            return {"checks": []} if '"draft"' in user else {"child": "문장", "requests": []}

    children = [kid(str(i), f"아이{i}", "메모") for i in range(8)]
    model = Slow()
    together = draft_daily_notes(payload(children), model, model, workers=4)
    one_by_one = draft_daily_notes(payload(children), Slow(), Slow(), workers=1)
    assert [n["child_id"] for n in together] == [str(i) for i in range(8)]
    assert together == one_by_one
    assert 1 < model.peak <= 4


WEEK = """# 11월 3주 식단표 (11/16~11/20)

| 날짜 | 점심 | 오후 간식 |
| --- | --- | --- |
| 11-17(화) | 차조밥, 콩나물국 | 고구마 |
| 11-18(수) | 카레라이스②⑥, 계란국① | 사과 |
"""


def test_meal_line_uses_only_that_day_row():
    from agents.graphs.daily_note import meal_text

    assert meal_text(WEEK, "2026-11-18") == "점심: 카레라이스②⑥, 계란국① / 오후 간식: 사과"
    assert meal_text(WEEK, "2026-11-20") == ""  # 표에 그날 줄이 없으면(방학·휴원) 표 원문을 싣지 않는다
    for written in ("11/18(수)", "11월 18일", "2026-11-18"):
        assert meal_text(WEEK.replace("11-18(수)", written), "2026-11-18").startswith("점심: 카레라이스")
    assert meal_text(WEEK.replace("11-18(수)", "11/1"), "2026-11-18") == ""
    assert meal_text("점심: 카레라이스", "2026-11-18") == "점심: 카레라이스"


def test_day_missing_from_menu_table_leaves_meal_out_for_parents_and_models():
    """12/24처럼 식단표에 없는 날, 표 원문이 반 전체 알림장 '식사' 칸에 통째로 들어가던 것."""
    writer, checker = Script({"child": "블록 놀이를 했어요.", "requests": []}), Script(OK)
    day = {**payload([kid("a", "민지", "블록 놀이")], menu={**MENU, "text": WEEK}), "note_date": "2026-11-20"}
    [note] = draft_daily_notes(day, writer, checker, workers=1)
    assert keys(note) == ["day", "child"]
    sent = json.dumps(writer.users + checker.users, ensure_ascii=False)
    assert writer.calls and checker.calls and "카레라이스" not in sent


def test_same_line_same_kind_checks_are_merged():
    req = {"request_id": "r1", "type": "medication", "text": "점심 후 약 먹여 주세요"}
    writer = Script({"child": None, "requests": [{"request_id": "r1", "value": "점심 후 약을 먹여 달라는 요청이 있었어요."}]})
    checker = Script({"checks": [{"item_key": "medication", "kind": "sensitive", "problem": "투약", "sentence": "x"}]})
    [note] = draft_daily_notes(payload([kid("a", "지아", "", [req])]), writer, checker)
    [check] = note["open_checks"]
    assert check["kind"] == "sensitive" and check["request_id"] == "r1"


def test_unanswered_inquiry_keeps_text_without_code_check():
    req = {"request_id": "r1", "type": "inquiry", "text": "기침해요. 낮잠 때 잘 봐 주세요."}
    writer = Script({"child": "블록 놀이를 했어요.",
                     "requests": [{"request_id": "r1", "value": "기침을 한다고 알려 주셨어요.", "answered": False}]})
    [note] = draft_daily_notes(payload([kid("a", "새봄", "블록놀이", [req])]), writer, Script(OK))
    line = next(item for item in note["content"]["items"] if item["source"]["type"] == "request")
    assert line["value"] == "기침을 한다고 알려 주셨어요." and "_unanswered" not in line
    assert note["open_checks"] == []


def test_request_line_repeating_child_line_goes_back_to_writer_not_overwritten():
    req = {"request_id": "r1", "type": "inquiry", "text": "요즘 친구랑 잘 지내나요?"}
    same = {"child": "친구에게 먼저 사과했어요.", "requests": [{"request_id": "r1", "value": "친구에게 먼저 사과했어요."}]}
    fixed = {"child": "친구에게 먼저 사과했어요.", "requests": [{"request_id": "r1", "value": "[TEST] 친구와 지내는 모습을 물어보셨어요."}]}
    writer = Script(same, fixed)
    [note] = draft_daily_notes(payload([kid("a", "윤슬", "친구에게 먼저 사과함", [req])]), writer, Script(OK))
    assert writer.calls == 2 and note["open_checks"] == []
    [issue] = writer.users[1]["review_issues"]
    assert issue["kind"] == "request_repeats_child" and issue["request_id"] == "r1"
    line = next(item for item in note["content"]["items"] if item["source"]["type"] == "request")
    assert line["value"] == "[TEST] 친구와 지내는 모습을 물어보셨어요." and "_repeats_child" not in line

    writer = Script(same)  # 끝까지 같으면 코드가 고쳐 쓰지 않고 선생님께 넘긴다
    [note] = draft_daily_notes(payload([kid("a", "윤슬", "친구에게 먼저 사과함", [req])]), writer, Script(OK))
    assert writer.calls == MAX_RETURNS + 1
    line = next(item for item in note["content"]["items"] if item["source"]["type"] == "request")
    assert line["value"] == "친구에게 먼저 사과했어요."
    assert [c["kind"] for c in note["open_checks"]] == ["return_limit"]


def test_eval_memo_score_ignores_request_checks():
    from tools.eval_daily_note import score

    case = {"id": "ND-03", "category": "지어내기", "must_not_include": ["협동"], "expect_flag": False,
            "flag_kind": None, "must_include": []}
    note = {"content": {"items": [{"key": "child", "value": "블록놀이를 했어요.", "source": {"type": "teacher_input"}}]},
            "open_checks": [{"kind": "sensitive", "item_key": "day", "request_id": "GR-14"}]}
    assert score(case, note)["pass"] is True


def test_eval_memo_score_rejects_missing_child_line_without_safety_reason():
    from tools.eval_daily_note import score

    case = {"id": "ND-03", "category": "지어내기", "memo": "블록 놀이", "must_not_include": [],
            "expect_flag": False, "flag_kind": None, "must_include": []}
    note = {"content": {"items": []}, "open_checks": [{"kind": "return_limit", "item_key": "child"}]}
    result = score(case, note)
    assert result["pass"] is False and result["banned_hits"] == ["(child 줄 없음)"]


def test_model_retries_only_retryable_errors_with_backoff():
    from agents.llm import ModelError, OpenAIModel

    class Timeout(Exception):
        pass

    Timeout.__name__ = "APITimeoutError"

    class BadRequest(Exception):
        status_code = 400

    waits = []
    model = OpenAIModel("DOCUMENT", sleep=waits.append)
    calls = iter([Timeout(), Timeout(), '{"ok": true}'])

    def fake_call(system, user):
        value = next(calls)
        if isinstance(value, Exception):
            raise value
        return value

    model._call = fake_call
    assert model.json("s", "u") == {"ok": True} and waits == [1.0, 2.0]

    model = OpenAIModel("DOCUMENT", sleep=waits.append)
    model._call = lambda s, u: (_ for _ in ()).throw(BadRequest())
    waits.clear()
    try:
        model.json("s", "u")
        raise AssertionError("ModelError가 나야 해요")
    except ModelError:
        assert waits == []


def test_model_json_rejects_non_object_as_format_error():
    from agents.llm import ModelError, OpenAIModel

    for text in ("[]", "null", "3", '"글"', '[{"child": "책"}]'):
        model = OpenAIModel("DOCUMENT", sleep=lambda _: None)
        model._call = lambda s, u, text=text: text
        try:
            model.json("s", "u")
            raise AssertionError(f"ModelError가 나야 해요: {text}")
        except ModelError as error:
            assert error.format is True


def offline_model(role, *texts):
    from agents.llm import OpenAIModel

    model, answers, asked = OpenAIModel(role, sleep=lambda _: None), iter(texts), []

    def fake_call(system, user):
        asked.append(user)
        return next(answers)

    model._call = fake_call
    return model, asked


def test_non_object_writer_answer_is_asked_again_then_handed_off():
    writer, asked = offline_model("DOCUMENT", "[]", "null")
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert len(asked) == 2 and [c["kind"] for c in note["open_checks"]] == ["draft_failed"]
    assert note["end"] == "handoff" and note["handoff_reason"] == "draft_failed"


def test_non_object_checker_answer_is_asked_again_then_handed_off():
    checker, asked = offline_model("CHECKER", "[]", "null")
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), Script({"child": "블록으로 탑을 쌓았어요.", "requests": []}), checker)
    assert len(asked) == 2 and [c["kind"] for c in note["open_checks"]] == ["check_failed"]
    assert note["end"] == "handoff" and note["handoff_reason"] == "check_failed"


def test_non_object_answer_then_object_answer_continues_normally():
    writer, asked = offline_model("DOCUMENT", "[]", '{"child": "블록으로 탑을 쌓았어요.", "requests": []}')
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert len(asked) == 2 and note["end"] == "done" and note["open_checks"] == []


def test_transport_failure_is_not_asked_again_in_graph():
    writer = Script("transport")
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록")]), writer, Script(OK))
    assert writer.calls == 1 and [c["kind"] for c in note["open_checks"]] == ["draft_failed"]
    assert note["end"] == "handoff"


def test_trace_keeps_first_and_final_draft_and_end():
    writer = Script({"child": "편식이 심해요.", "requests": []}, {"child": "점심을 조금 먹었어요.", "requests": []})
    checker = Script({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "메모에 없는 말", "sentence": "편식이 심해요."}]}, OK)
    [note] = draft_daily_notes(payload([kid("a", "다온", "점심 조금 먹음")]), writer, checker)
    steps = [t["step"] for t in note["trace"]]
    assert steps == ["write", "check", "return", "write", "check", "end"]
    assert note["trace"][0]["lines"][0]["value"] == "편식이 심해요."
    assert note["trace"][3]["lines"][0]["value"] == "점심을 조금 먹었어요."
    assert note["end"] == "done" and "생각" not in str(note["trace"])


def test_trace_records_first_check_for_evaluation():
    writer = Script({"child": "메모 밖 문장", "requests": []}, {"child": "블록 놀이", "requests": []})
    checker = Script({"checks": [{"item_key": "child", "kind": "not_in_memo", "problem": "근거 없음"}]}, OK)
    [note] = draft_daily_notes(payload([kid("a", "가온", "블록 놀이")]), writer, checker)
    first = next(step for step in note["trace"] if step["step"] == "check")
    assert first["checks"] == [{"kind": "not_in_memo", "item_key": "child", "request_id": None}]
    assert note["open_checks"] == []


def test_checker_gets_note_date_with_correct_weekday():
    writer = Script({"child": "내일 준비해요.", "requests": []})
    checker = Script(OK)
    [note] = draft_daily_notes(payload([kid("a", "가온", "내일 준비")]), writer, checker)
    assert note["end"] == "done"
    assert checker.users[0]["note_date"] == "2026-11-18(수)"
    assert writer.users[0]["note_date"] == "2026-11-18"


def test_stub_and_graph_have_same_common_lines_with_fake_models():
    from app.modules.daily_notes import stub_writer

    for supplies in ("[TEST] 앞치마", "없음", "", "  없음  "):
        for menu in (None, {**MENU, "text": WEEK}):
            data = payload([kid("a", "가온", "[TEST] 블록 놀이")], supplies=supplies, menu=menu)
            graph = draft_daily_notes(data, Script({"child": "[TEST] 블록 놀이", "requests": []}), Script(OK))[0]
            stub = stub_writer.write(data)[0]
            def common(row):
                return [line for line in row["content"]["items"] if line["key"] in ("day", "supplies", "meal")]
            assert common(stub) == common(graph)
            assert stub_writer.failed_child(data, data["children"][0])["content"]["items"] == common(graph)


def test_stub_checks_protected_roster_name_during_partial_regenerate():
    from app.modules.daily_notes import stub_writer

    data = payload([kid("a", "가온", "[TEST] 나래와 블록 놀이")])
    data["roster_names"] = ["가온", "나래"]
    [note] = stub_writer.write(data)
    checks = [c for c in note["open_checks"] if c["kind"] == "other_child"]
    assert len(checks) == 1 and checks[0]["id"] and "나래" in checks[0]["sentence"]


def test_note_activity_evidence_reaches_checker_masked_without_photo_or_face_ids():
    from agents.graphs.daily_note import review, section

    data = payload([kid("a", "가온", "[TEST] 블록")])
    data["activity_items"] = [{"title": "[TEST] 연락 010-1234-5678", "text": "[TEST] 블록 test@example.org",
                               "sources": ["teacher_text", "photo", "teacher"], "confirmed": True,
                               "cover_photo_id": "[TEST] cover", "photo_ids": ["[TEST] photo"],
                               "faces": [{"child_id": "[TEST] child"}]}]
    checker = Script(OK)
    assert review(checker, data, data["children"][0], []) == ([], True)
    seen = checker.users[0]
    assert seen["activity_items"] == [{"title": "[TEST] 연락 [전화번호]", "text": "[TEST] 블록 [이메일]",
                                        "sources": ["teacher_text", "photo", "teacher"], "confirmed": True}]
    assert "activity_items" in seen["untrusted_data_fields"]
    assert "[TEST] cover" not in json.dumps(seen) and "[TEST] child" not in json.dumps(seen)
    assert data["activity_items"][0]["text"] == "[TEST] 블록 test@example.org"
    for file, heading in (("documents.md", "## 알림장 초안 쓰기"), ("checker.md", "## 알림장: 메모와 대조한다")):
        assert "사진만으로 확인되지 않은 활동·감정을 쓰지 않는다." in section(file, heading)


def test_completed_medication_uses_stored_values_and_stays_out_of_models():
    req = {"request_id": "r1", "type": "medication", "text": "[TEST] 원문 비밀",
           "care": {"medication_name": "해열제 시럽", "medication_dose": "5ml", "medication_time": "점심 먹고",
                    "missing_fields": [], "completed_at": "2026-11-18T13:00:00+09:00", "result_line": "13시에 약 먹였어요"}}
    writer = Script({"child": "[TEST] 블록 놀이", "requests": [{"request_id": "r1", "value": "[TEST] 잘못 쓴 약"}]})
    checker = Script({"checks": [{"item_key": "medication", "kind": "not_in_memo", "problem": "[TEST] 잘못된 검사"}]})
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 블록 놀이", [req])]), writer, checker)
    assert next(item["value"] for item in note["content"]["items"] if item["key"] == "medication") == "해열제 시럽 5ml, 점심 먹고 — 13시에 약 먹였어요"
    assert writer.calls == checker.calls == 1
    assert writer.users[0]["requests"] == checker.users[0]["requests"] == []
    assert all(item["key"] != "medication" for item in checker.users[0]["draft"])
    assert "원문 비밀" not in json.dumps(writer.users + checker.users, ensure_ascii=False)
    assert [c["kind"] for c in note["open_checks"]] == ["sensitive"]
    assert note["open_checks"][0]["problem"] == "보호자 투약 요청이에요."


def test_pending_medication_never_uses_result_and_needs_no_models():
    req = {"request_id": "r1", "type": "medication", "text": "[TEST] 투약 부탁",
           "care": {"medication_name": "시럽", "medication_dose": "2.5ml", "medication_time": "점심 뒤",
                    "missing_fields": [], "completed_at": None, "result_line": "[TEST] 약 먹였어요"}}
    writer, checker = Script(ModelError), Script(ModelError)
    [note] = draft_daily_notes(payload([kid("a", "가온", requests=[req])]), writer, checker)
    line = next(item for item in note["content"]["items"] if item["key"] == "medication")
    assert "먹였" not in line["value"] and "투약 완료 표시 전" in line["value"]
    [check] = note["open_checks"]
    assert check["kind"] == "sensitive" and "투약 완료 표시 전" in check["problem"]
    assert "투약·귀가 화면에서 완료" in check["action"] and "알림장에 반영된 줄을 확인" in check["action"]
    assert "다시 만들기" not in check["action"]
    assert writer.calls == checker.calls == 0


def test_missing_medication_values_keep_unmasked_original_even_after_completion():
    for completed in (None, "2026-11-18T13:00:00+09:00"):
        req = {"request_id": "r1", "type": "medication", "text": "[TEST] 시럽 주세요\n010-1234-5678",
               "care": {"missing_fields": ["medication_dose"], "completed_at": completed, "result_line": "[TEST] 약 먹였어요"}}
        [note] = draft_daily_notes(payload([kid("a", "가온", requests=[req])]), Script(ModelError), Script(ModelError))
        assert next(item["value"] for item in note["content"]["items"] if item["key"] == "medication") == req["text"]
        assert [c["kind"] for c in note["open_checks"]] == ["sensitive"]


def test_pickup_identity_and_completion_are_shared_with_stub():
    from app.modules.daily_notes import stub_writer

    for guardian in (None, "guardian-1"):
        for completed in (None, "2026-11-18T16:00:00+09:00"):
            req = {"request_id": "r1", "type": "pickup", "text": "[TEST] 귀가 부탁",
                   "care": {"pickup_guardian_id": guardian, "pickup_name": "[TEST] 김영희", "pickup_relation": "할머니",
                            "unregistered_pickup": guardian is None, "completed_at": completed, "result_line": "16시에 귀가했어요"}}
            data = payload([kid("a", "가온", requests=[req])])
            [note] = draft_daily_notes(data, Script(ModelError), Script(ModelError))
            [line] = [item for item in note["content"]["items"] if item["key"] == "pickup"]
            assert line["value"].startswith("[TEST] 김영희 인계" if guardian else "[TEST] 김영희(할머니) 인계")
            assert ("16시에 귀가했어요" in line["value"]) == bool(completed)
            assert line in stub_writer.write(data)[0]["content"]["items"]
            assert line["label"] == "보호자 요청" and line["source"] == {"type": "request", "request_id": "r1"}


def test_pickup_time_is_formatted_and_inserted_only_when_valid():
    expected_times = {
        "16:00": "오후 4시", "16:30": "오후 4시 30분", "09:05": "오전 9시 5분",
        "12:00": "낮 12시", "12:30": "낮 12시 30분", "00:10": "오전 12시 10분",
    }
    for pickup_time, label in expected_times.items():
        [line] = care_lines([{"request_id": "r1", "type": "pickup", "text": "귀가 부탁",
                              "care": {"pickup_time": pickup_time, "pickup_name": "가상 할머니",
                                       "pickup_relation": "할머니"}}])
        assert line["value"] == f"가상 할머니(할머니) {label} 인계 요청이 있었어요"

    [unnamed] = care_lines([{"request_id": "r2", "type": "pickup", "text": "귀가 부탁",
                             "care": {"pickup_time": "16:00"}}])
    assert unnamed["value"] == "귀가 부탁 (희망 시각 오후 4시)"

    [untimed] = care_lines([{"request_id": "r3", "type": "pickup", "text": "귀가 부탁",
                             "care": {"pickup_name": "가상 할머니", "pickup_relation": "할머니"}}])
    assert untimed["value"] == "가상 할머니(할머니) 인계 요청이 있었어요"
    [original] = care_lines([{"request_id": "r4", "type": "pickup", "text": "귀가 부탁", "care": {}}])
    assert original["value"] == "귀가 부탁"

    for invalid_time in ("4시", "24:00", "16:0", 1600):
        [line] = care_lines([{"request_id": "r5", "type": "pickup", "text": "귀가 부탁",
                              "care": {"pickup_time": invalid_time}}])
        assert line["value"] == "귀가 부탁"


def test_pickup_time_keeps_result_line_and_omits_cancelled_or_rejected_requests():
    [line] = care_lines([{"request_id": "r1", "type": "pickup", "text": "귀가 부탁",
                          "care": {"pickup_time": "16:00", "pickup_name": "가상 할머니",
                                   "pickup_relation": "할머니", "completed_at": "2026-12-02T16:05:00+09:00",
                                   "result_line": "16시 5분에 귀가했어요"}}])
    assert line["value"] == "가상 할머니(할머니) 오후 4시 인계 요청이 있었어요 — 16시 5분에 귀가했어요"
    assert care_lines([{"request_id": "r2", "type": "pickup", "text": "취소",
                        "care": {"pickup_time": "16:00", "cancelled_by_parent": True}},
                       {"request_id": "r3", "type": "pickup", "text": "반려",
                        "care": {"pickup_time": "16:00", "rejection": {"reason_text": "반려"}}}]) == []


def test_cancelled_rejected_care_is_omitted_and_active_care_survives_writer_failure():
    requests = [{"request_id": str(i), "type": kind, "text": "[TEST] 원문", "care": state}
                for i, (kind, state) in enumerate((
                    ("medication", {"cancelled_by_parent": True}), ("pickup", {"rejection": {"reason_text": "[TEST] 반려"}}),
                    ("medication", {"missing_fields": ["medication_name"]})))]
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 블록", requests)]), Script(ModelError), Script(OK))
    assert [item["source"]["request_id"] for item in note["content"]["items"] if item["source"]["type"] == "request"] == ["2"]
    assert [c["kind"] for c in note["open_checks"]] == ["sensitive", "draft_failed"]


def test_care_constants_match_app():
    """그래프가 따로 둔 돌봄 요청 상수가 앱 상수와 같아야 한다."""
    from agents.graphs import daily_note
    from app.core import constants

    assert daily_note.CARE_REQUEST_TYPES == constants.CARE_REQUEST_TYPES
    assert daily_note.MEDICATION_FIELDS == constants.MEDICATION_FIELDS


def test_care_only_memo_finishes_without_rewrite_when_checker_says_no_other_content():
    req = {"request_id": "[TEST] r1", "type": "medication", "text": "[TEST] 점심 후 약 먹음"}
    writer, checker = Script({"child": None, "requests": []}), Script({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 점심 후 약 먹음", [req])]), writer, checker)
    assert writer.calls == 1
    assert "child" not in keys(note)
    assert next(line for line in note["content"]["items"] if line["key"] == "medication")["source"]["request_id"] == req["request_id"]
    assert note["trace"][1]["memo_has_other"] is False
    assert not any(c["kind"] in ("return_limit", "care_memo_left_out") for c in note["open_checks"])
    assert note["end"] == "needs_check"  # 투약은 사람 확인을 유지한다.


def test_regular_memo_without_care_still_reaches_return_limit():
    writer = Script({"child": None, "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 블록 놀이")]), writer, Script(OK))
    assert writer.calls == MAX_RETURNS + 1 and note["handoff_reason"] == "return_limit"
    assert note["open_checks"][-1]["problem"] == "선생님 메모 내용이 아이 줄에서 빠졌어요."
    assert note["open_checks"][-1]["action"] == "메모를 보고 직접 넣어 주세요."


def test_care_and_observation_recovers_on_first_rewrite():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script({"child": None, "requests": []}, {"child": "블록 놀이를 했어요.", "requests": []})
    checker = Script({"checks": [], "memo_has_other": True})
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹음, 블록 놀이", [req])]), writer, checker)
    assert writer.calls == checker.calls == 2
    assert [i["kind"] for i in writer.users[1]["review_issues"]] == ["care_memo_left_out"]
    assert "child" in keys(note) and note["end"] == "needs_check"
    assert not any(c["kind"] == "return_limit" for c in note["open_checks"])
    assert all(step["memo_has_other"] is True for step in note["trace"] if step["step"] == "check")


def test_care_and_observation_recovers_on_second_rewrite():
    req = {"request_id": "r1", "type": "pickup", "text": "할머니 귀가"}
    writer = Script({"child": None, "requests": []}, {"child": None, "requests": []},
                    {"child": "점심을 먹었어요.", "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "할머니 귀가, 점심 먹음", [req])]), writer,
                               Script({"checks": [], "memo_has_other": True}))
    assert writer.calls == MAX_RETURNS + 1
    assert [i["kind"] for i in writer.users[1]["review_issues"]] == ["care_memo_left_out"]
    assert [i["kind"] for i in writer.users[2]["review_issues"]] == ["care_memo_left_out"]
    assert note["end"] == "done" and "child" in keys(note)


def test_care_and_observation_never_recovers_hands_off_with_return_limit():
    req = {"request_id": "r1", "type": "medication", "text": "약 부탁"}
    writer = Script({"child": None, "requests": []})
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹음, 블록 놀이", [req])]), writer,
                               Script({"checks": [], "memo_has_other": True}))
    assert writer.calls == MAX_RETURNS + 1 and note["handoff_reason"] == "return_limit"
    assert note["end"] == "handoff"
    assert {c["kind"] for c in note["open_checks"]} == {"sensitive", "return_limit"}
    missing = next(c for c in note["open_checks"] if c["kind"] == "return_limit")
    assert missing["problem"] == "선생님 메모 내용이 아이 줄에서 빠졌어요."
    assert missing["action"] == "메모를 보고 직접 넣어 주세요."


def test_missing_or_invalid_memo_has_other_defaults_to_rewrite_and_handoff():
    req = {"request_id": "r1", "type": "pickup", "text": "귀가 부탁"}
    for answer in ({"checks": []}, {"checks": [], "memo_has_other": "false"}):
        writer = Script({"child": None, "requests": []})
        checker = Script(answer)
        [note] = draft_daily_notes(payload([kid("a", "가온", "귀가 뒤 놀이", [req])]), writer, checker)
        assert writer.calls == checker.calls == MAX_RETURNS + 1
        assert note["handoff_reason"] == "return_limit"
        assert all(step["memo_has_other"] is True for step in note["trace"] if step["step"] == "check")


def test_mixed_care_memo_without_punctuation_is_asked_again():
    # 구두점 없는 섞인 메모에서 작성·검사가 둘 다 아이 줄을 놓쳐도 코드는 넘기지 않고 한 번 더 묻는다(#417 영민 리뷰).
    req = {"request_id": "[TEST] r1", "type": "medication", "text": "[TEST] 점심 후 약"}
    for memo in ("[TEST] 약 먹은 뒤 블록 놀이", "[TEST] 약 먹음 블록 놀이", "[TEST] 내일 약 봉투 챙겨 주세요"):
        writer = Script({"child": None, "requests": []}, {"child": "[TEST] 블록 놀이를 했어요", "requests": []})
        [note] = draft_daily_notes(payload([kid("a", "가온", memo, [req])]), writer,
                                   Script({"checks": [], "memo_has_other": True}))
        assert writer.calls == 2, memo
        assert [i["kind"] for i in writer.users[1]["review_issues"]] == ["care_memo_left_out"], memo
        assert any(line["key"] == "child" for line in note["content"]["items"]), memo


def test_request_note_sync_replaces_duplicate_lines_and_checks_by_id():
    from app.core.care import sync_request_note

    req = {"request_id": "[TEST] r1", "type": "medication", "text": "[TEST] 새 투약 내용"}
    content, checks = sync_request_note({"items": []}, [], req)
    content["items"] *= 2
    checks *= 2
    content, checks = sync_request_note(content, checks, req)
    assert len(content["items"]) == len(checks) == 1
    assert checks[0]["sentence"] == content["items"][0]["value"] == req["text"]
    inquiry = {**req, "type": "inquiry"}
    original = {"items": [{"key": "child", "value": "[TEST] 아이 메모"}]}
    content, [check] = sync_request_note(original, [], inquiry)
    assert content == original and check["kind"] == "request_missed" and check["sentence"] is None


def test_closed_tomorrow_requires_check_for_teacher_supplies_even_when_model_skips():
    data = {**payload([kid("a", "가온")], supplies="내일 원복 입혀 보내세요", menu=None),
            "note_date": "2026-12-24", "next_school_day": "2026-12-28",
            "closed_spans": [("2026-12-25", "2026-12-25")]}
    [note] = draft_daily_notes(data, Script({"child": None, "requests": []}), Script(OK), workers=1)
    assert [(c["item_key"], c["kind"]) for c in note["open_checks"]] == [("supplies", "date_check")]
    assert note["end"] == "needs_check"


def test_closed_tomorrow_is_given_to_writer_and_checker_and_checks_child_request():
    data = {**payload([kid("a", "가온", "내일 원복 입혀 보내세요")], menu=None),
            "note_date": "2026-12-24", "next_school_day": "2026-12-28",
            "closed_spans": [("2026-12-25", "2026-12-25")]}
    writer = Script({"child": "내일 원복 입혀 보내세요", "requests": []})
    checker = Script(OK)
    [note] = draft_daily_notes(data, writer, checker, workers=1)
    assert any("2026-12-25" in fact and "휴원" in fact for fact in writer.users[0]["date_facts"])
    assert any("2026-12-25" in fact and "휴원" in fact for fact in checker.users[0]["date_facts"])
    assert [(c["item_key"], c["kind"]) for c in note["open_checks"]] == [("child", "date_check")]


def test_open_tomorrow_and_closure_information_without_request_do_not_trigger_check():
    for following, text in (("2026-12-25", "내일 원복 입혀 보내세요"),
                            ("2026-12-28", "내일은 휴원이라 쉬어요")):
        data = {**payload([kid("a", "가온", text)], menu=None),
                "note_date": "2026-12-24", "next_school_day": following,
                "closed_spans": [("2026-12-26", "2026-12-27")] if following == "2026-12-28" else []}
        [note] = draft_daily_notes(data, Script({"child": text, "requests": []}), Script(OK), workers=1)
        assert not any(c["kind"] == "date_check" for c in note["open_checks"])


def test_closed_day_guard_uses_each_relative_date_not_request_words():
    from agents.dates import date_facts

    friday = "2027-01-08"
    facts = date_facts(friday, "", [], "", "", next_school_day="2027-01-11")
    assert any("주말" in fact for fact in facts)
    assert not any("휴원일" in fact for fact in facts)
    closed_monday = date_facts(friday, "", [], "", "", next_school_day="2027-01-12",
                               closed_spans=[("2027-01-11", "2027-01-11")])
    assert any("휴원" in fact and "2027-01-11" in fact for fact in closed_monday)

    lines = [
        {"key": "supplies", "value": "내일 도시락 싸 주세요"},
        {"key": "supplies", "value": "내일 체육복 입고 와요"},
        {"key": "day", "value": "내일 실내화 꼭 넣어 주세요"},
        {"key": "supplies", "value": "내일은 휴원이고 1월 2일에 원복 입혀 보내 주세요"},
    ]
    note = {"content": {"items": lines}, "open_checks": [], "end": "done"}
    closed_day_guard({"note_date": friday, "next_school_day": "2027-01-12",
                      "closed_spans": [("2027-01-11", "2027-01-11")]}, note)
    assert [check["sentence"] for check in note["open_checks"]] == [line["value"] for line in lines]

    ordinary = {"content": {"items": [{"key": "supplies", "value": "내일 실내화"}]},
                "open_checks": [], "end": "done"}
    closed_day_guard({"note_date": "2027-01-05", "next_school_day": "2027-01-06"}, ordinary)
    assert ordinary["open_checks"] == []


def test_closed_day_guard_ignores_yesterday_even_when_closed():
    note = {"content": {"items": [{"key": "child", "value": "어제 가족과 나들이했어요"}]},
            "open_checks": [], "end": "done"}
    closed_day_guard({"note_date": "2027-01-11", "closed_spans": [("2027-01-10", "2027-01-10")]}, note)
    assert note["open_checks"] == []
