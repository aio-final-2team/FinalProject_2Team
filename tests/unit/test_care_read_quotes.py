"""글로만 온 투약·귀가 요청 읽기: 코드는 AI가 옮긴 값이 보호자 글에 글자 그대로 있는지만 본다."""

import pytest

from app.modules.requests.care_read import empty_fields, quoted_values

MED = ("medication_name", "medication_dose", "medication_time")
BODY = "[TEST] 점심 먹고 콧물 시럽 2.5ml 먹여 주세요."


def test_values_copied_from_the_text_are_kept():
    proposal = {"medication_name": "콧물 시럽", "medication_dose": "2.5ml", "medication_time": "점심 먹고"}
    assert quoted_values(BODY, proposal, MED) == proposal


@pytest.mark.parametrize("proposal,kept", [
    ({"medication_name": "해열제", "medication_dose": "2.5ml"}, {"medication_dose": "2.5ml"}),      # 글에 없는 약 이름
    ({"medication_dose": "5ml"}, {}),                                                               # 글과 다른 용량
    ({"medication_dose": "2.5"}, {}),                                                               # 단위를 뗀 용량
    ({"medication_dose": "2.5m"}, {}),                                                              # 단위 중간에서 자름
    ({"medication_dose": "2.5 ml 먹여"}, {"medication_dose": "2.5 ml 먹여"}),                       # 단위까지 그대로면 받음
    ({"medication_dose": "2"}, {}),                                                                 # 숫자 앞부분만 자름
    ({"medication_time": "12:30"}, {}),                                                             # 계산해 넣은 시각
    ({"medication_dose": "2.5 ml"}, {"medication_dose": "2.5 ml"}),                                 # 띄어쓰기만 다름
    ({"medication_name": None, "medication_dose": "", "medication_time": 12}, {}),                  # 비었거나 글이 아님
    ({"pickup_name": "콧물 시럽"}, {}),                                                             # 읽으라고 한 칸이 아님
    ("시럽 2.5ml", {}),                                                                             # 답 모양이 아님
])
def test_anything_not_written_by_the_parent_is_dropped(proposal, kept):
    assert quoted_values(BODY, proposal, MED) == kept


def test_sensitive_text_and_overlong_values_are_not_stored():
    body = "[TEST] 이모(010-1234-5678)가 데리러 가요. " + "가" * 120
    proposal = {"pickup_name": "010-1234-5678", "pickup_relation": "가" * 120}
    assert quoted_values(body, proposal, ("pickup_name", "pickup_relation")) == {}


@pytest.mark.parametrize("req_type,detail,expected", [
    ("medication", {}, list(MED)),
    ("medication", {"medication_name": "시럽", "medication_dose": " ", "medication_time": "12:30"}, ["medication_dose"]),
    ("medication", {"medication_name": "시럽", "medication_dose": "5ml", "medication_time": "12:30"}, []),
    ("pickup", {"pickup_name": None, "pickup_relation": None}, ["pickup_name", "pickup_relation"]),
    ("pickup", {"pickup_guardian_id": "g1", "pickup_name": "[TEST] 김보호", "pickup_relation": None}, []),  # 등록 인계자
    ("inquiry", {}, []),
])
def test_only_blank_fields_of_text_only_care_requests_are_read(req_type, detail, expected):
    assert empty_fields(req_type, detail) == expected
