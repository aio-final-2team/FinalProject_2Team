"""글로만 온 투약·귀가 요청 읽기: 코드는 AI가 옮긴 값이 보호자 글에 글자 그대로 있는지만 본다."""

import json
from pathlib import Path

import pytest

from app.modules.requests.care_read import _quoted, empty_fields, quoted_values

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


@pytest.mark.parametrize("body,proposal,kept", [
    # 띄어쓰기로만 이어 쓴 두 값은 잘린 값이 아님
    ("해열제 12ml 12시 30분에 먹여 주세요", {"medication_dose": "12ml", "medication_time": "12시 30분"}, True),
    ("해열제 12ml, 12시 30분에 먹여 주세요", {"medication_dose": "12ml", "medication_time": "12시 30분"}, True),
    ("해열제 12ml\n12:30 에 먹여 주세요", {"medication_dose": "12ml", "medication_time": "12:30"}, True),
    ("해열제 2.5 ml 12시 30분", {"medication_dose": "2.5ml", "medication_time": "12시 30분"}, True),
    ("해열제 12ml 12:30에 먹여 주세요", {"medication_dose": "12ml", "medication_time": "12:30"}, True),
    ("점심 12:30에 해열제", {"medication_time": "2:30"}, False),
    ("점심 12:30에 해열제", {"medication_time": "12:3"}, False),
    # 띄어 써도 단위를 떼거나 숫자를 자른 값은 버림
    ("해열제 2.5 ml 먹여 주세요", {"medication_dose": "2.5"}, False),
    ("해열제 2.5 ml 먹여 주세요", {"medication_dose": "5ml"}, False),
    ("해열제 2. 5ml 먹여 주세요", {"medication_dose": "5ml"}, False),
    ("해열제 1 5ml 먹여 주세요", {"medication_dose": "5ml"}, False),
    ("해열제 12ml 12시 30분에 먹여 주세요", {"medication_dose": "2ml", "medication_time": "2시 30분"}, False),
    ("해열제 12ml 12시 30 분에 먹여 주세요", {"medication_time": "12시 30"}, False),
])
def test_values_joined_only_by_spaces_are_not_cut_values(body, proposal, kept):
    assert quoted_values("[TEST] " + body, proposal, MED) == (proposal if kept else {})


def test_the_web_card_and_the_server_share_one_table():
    """보호자가 확인 카드에서 글을 고칠 때 웹(quoted.ts)도 같은 표로 같은 답을 내요(apps/web/tests/quoted.test.mjs)."""
    cases = json.loads((Path(__file__).resolve().parents[2] / "apps/web/tests/quoted-cases.json").read_text(encoding="utf-8"))
    assert [_quoted(value, body) for value, body, _ in cases] == [kept for *_, kept in cases]


def test_sensitive_text_and_overlong_values_are_not_stored():
    body = "[TEST] 이모(010-1234-5678)가 데리러 가요. " + "가" * 120
    proposal = {"pickup_name": "010-1234-5678", "pickup_relation": "가" * 120}
    assert quoted_values(body, proposal, ("pickup_name", "pickup_relation")) == {}


@pytest.mark.parametrize("req_type,detail,expected", [
    ("medication", {}, list(MED)),  # 날짜 칸이 생기기 전 요청은 날짜를 읽지 않아요
    ("medication", {"care_date_source": None}, [*MED, "care_date"]),
    ("medication", {"medication_name": "시럽", "medication_dose": " ", "medication_time": "12:30", "care_date_source": None}, ["medication_dose", "care_date"]),
    ("medication", {"medication_name": "시럽", "medication_dose": "5ml", "medication_time": "12:30"}, []),
    ("medication", {"medication_name": "시럽", "medication_dose": "5ml", "medication_time": "12:30",
                    "care_date_source": "screen"}, []),  # 화면이 고른 날은 읽지 않아요
    ("pickup", {"pickup_name": None, "pickup_relation": None}, ["pickup_name", "pickup_relation"]),
    ("pickup", {"pickup_guardian_id": "g1", "pickup_name": "[TEST] 김보호", "pickup_relation": None, "care_date_source": None}, ["care_date"]),  # 등록 인계자
    ("inquiry", {}, []),
])
def test_only_blank_fields_of_text_only_care_requests_are_read(req_type, detail, expected):
    assert empty_fields(req_type, detail) == expected


@pytest.mark.parametrize("row,said,want", [
    ("내일, 이번 주 목요일", "2027-01-01", "2026-12-31"),  # 줄은 맞게 고르고 옆줄 날짜를 옮긴 것
    ("다음 주 월요일", "2027-01-04", "2027-01-04"),
    (None, "2027-01-20", "2027-01-20"),
    ("없는 줄", "2026-12-31", "2026-12-31"),
    ("오늘, 이번 주 수요일", "none", None),
    ("오늘, 이번 주 수요일", "unclear", "check"),
])
def test_the_date_comes_from_the_calendar_row_the_model_picked(row, said, want):
    from datetime import date
    from types import SimpleNamespace
    from app.modules.requests.care_read import propose

    model = SimpleNamespace(json=lambda system, user: {"care_day": row, "care_date": said})
    got = propose("medication", "[TEST] 내일 콧물약 먹여 주세요", ["care_date"], model, sent=date(2026, 12, 30))
    assert (str(got["care_date"]) if "care_date" in got else None) == want
