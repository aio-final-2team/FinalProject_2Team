"""알림장 초안 그래프: 가짜 모델로 흐름(쓰기 → 코드 검사 → 검사 AI → 돌려보내기)을 확인한다."""

import json
import pytest

from agents.graphs.daily_note import MAX_RETURNS, care_lines, closed_day_unread, draft_daily_notes
from agents.llm import ModelError

MENU = {"day": "2026-11-18", "document_id": "doc-menu", "title": "11월 3주 식단표", "text": "점심: 카레라이스"}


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


class Checks(Script):
    """일반 검사 답은 차례로 돌려주고, 다시 묻는 질문에는 recheck(질문, 문장)의 답을 번호마다 붙인다."""

    def __init__(self, *answers, recheck=lambda question, text: False):
        super().__init__(*answers)
        self.recheck, self.asked = recheck, []

    def json(self, system, user):
        data = json.loads(user)
        if "sentences" not in data:
            return super().json(system, user)
        question = system.split("## 질문: ")[1].split("\n")[0]
        self.asked.append((question, data))
        return {"answers": [{"no": row["no"], "answer": self.recheck(question, row["text"])} for row in data["sentences"]]}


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


def test_same_letters_as_a_roster_name_follow_the_answer_not_the_letters():
    children = [kid("a", "지안", "하늘이 맑아 산책함. 하늘이랑 뜀"), kid("b", "하늘")]
    writer = Script({"child": "하늘이 맑아 산책했어요. 하늘이랑 뛰었어요.", "requests": []})
    checker = Checks(OK, recheck=lambda question, text: "이랑" in text)
    note = draft_daily_notes(payload(children), writer, checker)[0]
    [check] = note["open_checks"]
    assert (check["kind"], check["sentence"]) == ("other_child", "하늘이랑 뛰었어요.")
    [(question, asked)] = checker.asked
    assert question == "other_child" and "하늘" not in str(asked)  # 이름과 겹치는 자리는 모두 가려 보낸다
    assert [row["text"] for row in asked["sentences"]] == [
        "[가림1]이 맑아 산책했어요.", "[가림1]이랑 뛰었어요.", "[가림1]이 맑아 산책함.", "[가림1]이랑 뜀"]
    calm = draft_daily_notes(payload(children), writer, Checks(OK))[0]
    assert calm["open_checks"] == [] and calm["end"] == "done"


def test_unclear_name_is_left_for_teacher_with_other_words():
    children = [kid("a", "지안", "지아랑 블록 다툼, 화해함"), kid("b", "지아")]
    writer = Script({"child": "친구와 블록으로 다퉜다가 화해했어요.", "requests": []})
    for checker in (Checks(OK, recheck=lambda question, text: None), Script(OK)):
        note = draft_daily_notes(payload(children), writer, checker)[0]
        assert [(c["kind"], c["problem"]) for c in note["open_checks"]] == [
            ("other_child", "메모에 다른 아이 이름일 수 있는 말이 있어요.")]


def test_other_class_names_are_suspected_and_own_name_is_not():
    data = payload([kid("a", "지우", "지우가 지우개로 그렸어요. 보람이한테 책을 줌")])
    data |= {"roster_names": ["지우"], "mask_names": ["지우", "지", "보람"], "classroom": {"name": "보람반"}}
    writer = Script({"child": "보람반에서 책을 읽었어요.", "requests": []})
    checker = Checks(OK, recheck=lambda question, text: True)
    [note] = draft_daily_notes(data, writer, checker)
    [(_, asked)] = checker.asked
    assert [row["text"] for row in asked["sentences"]] == ["[가림1]이한테 책을 줌"]
    assert note["open_checks"][0]["problem"] == "메모에 다른 아이 이름이 있어요."


def test_nickname_found_by_checker_is_kept_without_any_suspicion():
    found = {"checks": [{"item_key": "child", "kind": "other_child", "problem": "솔이라는 친구 이야기예요.", "sentence": None}]}
    checker = Checks(found)
    [note] = draft_daily_notes(payload([kid("a", "가온", "솔이랑 놀았어요")]), Script({"child": "블록 놀이를 했어요."}), checker)
    assert [c["kind"] for c in note["open_checks"]] == ["other_child"] and checker.asked == []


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


MEDICINE = {"request_id": "r1", "type": "medication", "text": "약 부탁"}


@pytest.mark.parametrize("general, again, calls, missing", [
    (False, False, 1, False),  # 둘 다 처리뿐이라고 하면 돌봄 줄만 남긴다
    (False, True, MAX_RETURNS + 1, True),  # 다시 물어 다른 내용이 있으면 돌려보내고, 끝까지 비면 선생님께 알린다
    (True, False, MAX_RETURNS + 1, True),  # 하나라도 있다고 하면 살린다
])
def test_care_only_memo_needs_two_noes(general, again, calls, missing):
    writer = Script({"child": None, "requests": []})
    checker = Checks({"checks": [], "memo_has_other": general}, recheck=lambda question, text: again)
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹였어요. 그림책을 봤어요.", [MEDICINE])]), writer, checker)
    assert writer.calls == checker.calls == calls
    assert any(c["problem"] == "선생님 메모 내용이 아이 줄에서 빠졌어요." for c in note["open_checks"]) is missing
    # 둘 다 처리뿐이라고 해도 아이 줄이 빠진 것은 선생님 확인으로 남긴다(T38 V2-07)
    assert any(c["problem"] == "선생님 메모를 투약·귀가 처리로만 보고 아이 줄에 넣지 않았어요."
               for c in note["open_checks"]) is (not missing)
    assert any(c["item_key"] == "medication" for c in note["open_checks"])  # 투약 사람 확인은 따로 남는다
    # 같은 메모는 다시 쓰기를 해도 한 번만 묻고, 그 메모 문장만 보낸다.
    assert [(q, [r["text"] for r in data["sentences"]]) for q, data in checker.asked] == (
        [] if general else [("care_memo", ["약 먹였어요.", "그림책을 봤어요."])])


def test_care_memo_answer_brings_the_missing_line_back():
    writer = Script({"child": None, "requests": []}, {"child": "그림책을 봤어요.", "requests": []})
    checker = Checks({"checks": [], "memo_has_other": False}, recheck=lambda question, text: "그림책" in text)
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹였어요. 그림책을 봤어요.", [MEDICINE])]), writer, checker)
    assert [i["kind"] for i in writer.users[1]["review_issues"]] == ["care_memo_left_out"]
    assert "child" in keys(note) and note["end"] == "needs_check"


@pytest.mark.parametrize("answer", [None, "false", "빠짐"])
def test_unclear_care_memo_goes_to_teacher_without_more_rewrites(answer):
    writer = Script({"child": None, "requests": []})
    checker = Checks({"checks": [], "memo_has_other": False}, recheck=lambda question, text: answer)
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹였어요.", [MEDICINE])]), writer, checker)
    assert writer.calls == 1 and note["handoff_reason"] == "check_failed"
    assert "메모에 투약·귀가 말고 알릴 내용이 있는지 확인하지 못했어요." in [c["problem"] for c in note["open_checks"]]
    assert len(checker.asked) == (1 if answer is None else 2)  # 모양이 틀린 답만 한 번 더 묻는다


def test_checker_held_child_check_keeps_return_limit_held():
    writer = Script({"child": None, "requests": []})
    checker = Checks({"checks": [{"item_key": "child", "kind": "sensitive", "problem": "확인", "action": "살펴봐요"}],
                      "memo_has_other": False}, recheck=lambda question, text: True)
    [note] = draft_daily_notes(payload([kid("a", "가온", "약 먹고 블록 놀이", [MEDICINE])]), writer, checker)
    assert note["handoff_reason"] == "return_limit" and writer.calls == 2
    assert any(c["problem"] == "선생님 메모를 알림장에 옮기지 않았어요." for c in note["open_checks"])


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
    checker = Checks(OK, recheck=lambda question, text: True)
    note = draft_daily_notes(payload(children), Script({"child": None}), checker)[0]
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


def test_meal_line_uses_only_that_day_row():
    from agents.graphs.daily_note import menu_for_day

    assert menu_for_day(payload([])) == "점심: 카레라이스"
    assert menu_for_day(dict(payload([]), note_date="2026-11-20")) is None
    assert menu_for_day(payload([], menu=None)) is None


def test_day_missing_from_menu_table_leaves_meal_out_for_parents_and_models():
    """12/24처럼 식단표에 없는 날, 표 원문이 반 전체 알림장 '식사' 칸에 통째로 들어가던 것."""
    writer, checker = Script({"child": "블록 놀이를 했어요.", "requests": []}), Script(OK)
    day = {**payload([kid("a", "민지", "블록 놀이")], menu=MENU), "note_date": "2026-11-20"}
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
        for menu in (None, MENU):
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


def test_missing_medication_values_never_copy_original_even_after_completion():
    # 적힌 약·양이 모자라도 원문은 옮기지 않아요. 선생님이 먹였다고 남긴 뒤에는 그 기록만 붙어요.
    for completed, expected in ((None, "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
                                ("2026-11-18T13:00:00+09:00", "투약 요청을 선생님이 확인했어요. — [TEST] 약 먹였어요")):
        req = {"request_id": "r1", "type": "medication", "text": "[TEST] 시럽 주세요\n010-1234-5678",
               "care": {"missing_fields": ["medication_dose"], "completed_at": completed, "result_line": "[TEST] 약 먹였어요"}}
        [note] = draft_daily_notes(payload([kid("a", "가온", requests=[req])]), Script(ModelError), Script(ModelError))
        assert next(item["value"] for item in note["content"]["items"] if item["key"] == "medication") == expected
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
    assert unnamed["value"] == "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요. 희망 시각은 오후 4시예요."

    [untimed] = care_lines([{"request_id": "r3", "type": "pickup", "text": "귀가 부탁",
                             "care": {"pickup_name": "가상 할머니", "pickup_relation": "할머니"}}])
    assert untimed["value"] == "가상 할머니(할머니) 인계 요청이 있었어요"
    [original] = care_lines([{"request_id": "r4", "type": "pickup", "text": "귀가 부탁", "care": {}}])
    assert original["value"] == "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요."

    for invalid_time in ("4시", "24:00", "16:0", 1600):
        [line] = care_lines([{"request_id": "r5", "type": "pickup", "text": "귀가 부탁",
                              "care": {"pickup_time": invalid_time}}])
        assert line["value"] == "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요."


def test_incomplete_care_request_does_not_copy_unrelated_question_into_note():
    originals = ("진단이 뭔지 알려 주세요. 왜 아픈지도 궁금해요.", "열이 왜 나는지요.")
    cases = (
        ("medication", {"missing_fields": ["medication_name"]}, "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
        ("pickup", {"missing_fields": ["pickup_name"]}, "하원 요청을 받았어요. 선생님이 내용을 확인하고 있어요."),
    )
    for original in originals:
        for request_type, care, safe_value in cases:
            [line] = care_lines([{"request_id": "r1", "type": request_type, "text": original, "care": care}])
            assert line["value"] == safe_value
            assert original not in line["value"]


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
    writer, checker = Script({"child": None, "requests": []}), Checks({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "[TEST] 점심 후 약 먹음", [req])]), writer, checker)
    assert writer.calls == 1
    assert "child" not in keys(note)
    assert next(line for line in note["content"]["items"] if line["key"] == "medication")["source"]["request_id"] == req["request_id"]
    check = next(step for step in note["trace"] if step["step"] == "check")
    assert check["memo_has_other"] is False and check["beyond_care"] is False
    assert [question for question, _ in checker.asked] == ["care_memo"]  # 처리뿐이라는 답은 한 번 더 묻는다
    assert not any(c["kind"] in ("return_limit", "care_memo_left_out") for c in note["open_checks"])
    assert note["end"] == "needs_check"  # 투약은 사람 확인을 유지한다.


def test_v2_07_observation_is_not_silently_dropped_when_both_checks_misread():
    """T38 V2-07: 귀가 요청만 있는 아이의 관찰 메모를 검사 AI가 두 번 다 '처리뿐'으로 잘못 읽어도 말없이 끝나지 않는다."""
    req = {"request_id": "[TEST] p1", "type": "pickup", "text": "[TEST] 가상 보호자 인계 요청",
           "care": {"pickup_guardian_id": "g-1", "pickup_name": "가상 보호자"}}
    writer, checker = Script({"child": None, "requests": []}), Checks({"checks": [], "memo_has_other": False})
    [note] = draft_daily_notes(payload([kid("a", "가온", "색종이 접기. 내일 앞치마 준비.", [req])]), writer, checker)
    assert writer.calls == 1  # 다시 쓰지는 않는다
    assert "child" not in keys(note)
    [check] = [c for c in note["open_checks"] if c["item_key"] == "child"]
    assert check["kind"] == "sensitive" and check["problem"] == "선생님 메모를 투약·귀가 처리로만 보고 아이 줄에 넣지 않았어요."
    assert note["end"] == "needs_check"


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
    assert checks[0]["sentence"] == content["items"][0]["value"] == "투약 요청을 받았어요. 선생님이 내용을 확인하고 있어요."
    inquiry = {**req, "type": "inquiry"}
    original = {"items": [{"key": "child", "value": "[TEST] 아이 메모"}]}
    content, [check] = sync_request_note(original, [], inquiry)
    assert content == original and check["kind"] == "request_missed" and check["sentence"] is None


CLOSED = {"note_date": "2026-12-24", "closed_spans": [("2026-12-25", "2026-12-25")], "menu": None}


def test_every_sentence_is_asked_when_a_closed_day_comes_before_next_attendance():
    data = {**payload([kid("a", "가온", "내일 원복 입혀 보내세요"), kid("b", "나래")], supplies="물통\n금욜에 장화"), **CLOSED,
            "activities": "눈을 만졌어요. 그날 봐요!"}
    writer = Script({"child": "내일 원복 입혀 보내세요.", "requests": []})
    checker = Checks(OK, recheck=lambda question, text: text in ("그날 봐요!", "금욜에 장화", "내일 원복 입혀 보내세요."))
    first, second = draft_daily_notes(data, writer, checker, workers=1)
    # 날짜 낱말이 없는 문장까지 모두 번호를 붙여 묻고, 반 공통 글은 아이마다가 아니라 한 번만 묻는다.
    assert [[row["text"] for row in asked["sentences"]] for _, asked in checker.asked] == [
        ["눈을 만졌어요.", "그날 봐요!", "물통", "금욜에 장화"], ["내일 원복 입혀 보내세요."]]
    assert checker.asked[0][1]["facts"]["calendar"][:4] == [
        "2026-12-25(금) 쉬는 날", "2026-12-26(토) 쉬는 날", "2026-12-27(일) 쉬는 날", "2026-12-28(월) 여는 날 · 다음 등원일"]
    shared = [("day", "그날 봐요!"), ("supplies", "금욜에 장화")]
    assert [(c["item_key"], c["sentence"]) for c in first["open_checks"]] == shared + [("child", "내일 원복 입혀 보내세요.")]
    assert [(c["item_key"], c["sentence"]) for c in second["open_checks"]] == shared
    assert all(c["kind"] == "date_check" and "12/25(금)~12/27(일)은 원이 쉬어요." in c["action"] for c in first["open_checks"])
    assert first["end"] == second["end"] == "needs_check"


@pytest.mark.parametrize("day, spans, asked", [
    ("2026-12-17", [], False), ("2026-12-16", [("2026-12-18", "2026-12-18")], False),  # 다음 등원일 앞에 쉬는 날이 없다
    ("2026-12-18", [], True), ("2026-12-16", [("2026-12-17", None)], True)])
def test_calendar_not_words_decides_what_is_asked(day, spans, asked):
    for text in ("월욜에 봐요", "오늘은 연못을 돌았어요"):
        data = {**payload([kid("a", "가온", text)], menu=None), "note_date": day, "closed_spans": spans}
        checker = Checks(OK)
        [note] = draft_daily_notes(data, Script({"child": text}), checker, workers=1)
        assert bool(checker.asked) is asked and note["open_checks"] == []


def test_checker_and_writer_get_calendar_facts():
    data = {**payload([kid("a", "가온", "내일 원복 입혀 보내세요")]), **CLOSED, "next_school_day": "2026-12-28"}
    writer, checker = Script({"child": "내일 원복 입혀 보내세요"}), Checks(OK)
    draft_daily_notes(data, writer, checker, workers=1)
    for seen in (writer.users[0], checker.users[0]):
        assert any("2026-12-25" in fact and "휴원" in fact for fact in seen["date_facts"])
    assert checker.users[0]["calendar"][0] == "2026-12-25(금) 쉬는 날" and len(checker.users[0]["calendar"]) == 14


def test_closed_day_answer_does_not_remove_or_repeat_the_checkers_date_check():
    text = "내일 원복 입혀 보내세요."
    other = {"item_key": "child", "kind": "date_check", "problem": "지난 마감이에요.", "sentence": "마감은 어제예요."}
    same = {"item_key": "child", "kind": "date_check", "problem": "내일은 쉬는 날이에요.", "sentence": text}
    data = {**payload([kid("a", "가온", text)], supplies="없음"), **CLOSED}
    for found, count in ((other, 2), (same, 1)):
        checker = Checks({"checks": [found]}, recheck=lambda question, sentence: sentence == text)
        [note] = draft_daily_notes(data, Script({"child": f"{text} 마감은 어제예요."}), checker, workers=1)
        assert note["open_checks"][0]["problem"] == found["problem"] and len(note["open_checks"]) == count


@pytest.mark.parametrize("checker", [Script(OK), Script(ModelError), Script("transport")])
def test_failed_closed_day_question_leaves_every_line_to_teacher(checker):
    data = {**payload([kid("a", "가온")], supplies="물통"), **CLOSED}
    [note] = draft_daily_notes(data, Script({}), checker, workers=1)
    assert [(c["item_key"], c["sentence"]) for c in note["open_checks"]] == [
        ("day", "재롱잔치 노래를 배웠어요."), ("supplies", "물통")]
    assert {c["problem"] for c in note["open_checks"]} == {"쉬는 날이 끼어 있는데 날짜를 다시 보지 못했어요."}


def test_changed_line_or_calendar_after_reading_goes_to_teacher():
    data = {**payload([kid("a", "가온")], supplies="물통"), **CLOSED}
    [note] = draft_daily_notes(data, Script({}), Checks(OK), workers=1)
    read, items = note["day_read"], note["content"]["items"]

    def left(changed, day_read=read, items=items, **options):
        return [c["sentence"] for c in closed_day_unread(changed, {"content": {"items": items}, "open_checks": []},
                                                         day_read, **options)["open_checks"]]

    assert left(data) == []
    assert left(data, items=[*items, {"key": "pickup", "value": "할머니 인계"}]) == ["할머니 인계"]
    assert left({**data, "closed_spans": [("2026-12-25", "2026-12-28")]}) == ["재롱잔치 노래를 배웠어요.", "물통"]
    # 대역은 뜻을 읽지 못한다. 휴원·방학이 낀 날만 모든 줄을 남기고 보통 주말은 지나간다.
    assert left(data, None, weekends=False) == ["재롱잔치 노래를 배웠어요.", "물통"]
    assert left({**data, "note_date": "2026-12-18", "closed_spans": []}, None, weekends=False) == []
