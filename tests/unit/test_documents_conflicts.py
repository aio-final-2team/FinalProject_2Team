"""자료 글에서 날짜·숫자가 적힌 줄을 찾는 시험. 달력과 행사 점검이 쓴다."""

import pytest

from app.modules.documents import extract_facts, parse_document
from app.modules.documents.conflicts import normalize_label


def facts(body, effective_from="2026-11-16"):
    doc = parse_document(
        f"---\nid: DOC\ntitle: \"안내\"\ndoc_type: notice\nkindergarten_id: KG-DEMO-01\n"
        f"classroom_keys: []\neffective_from: {effective_from}\nvisibility: all\n"
        f"source: virtual\nis_virtual: true\n---\n\n## 1쪽 안내\n{body}\n"
    )
    return [(f.label, f.kind, f.value) for f in extract_facts(doc)]


def test_different_event_with_similar_name_is_not_compared():
    assert normalize_label("2학기 개학") != normalize_label("개학")
    assert normalize_label("재롱잔치 총연습") != normalize_label("**재롱잔치** (햇살 구민회관 소강당, 10:30)")
    assert normalize_label("12월 재롱잔치 초대장") == "재롱잔치"
    assert normalize_label("만 3세반 숲 체험 안내") == "숲 체험"


@pytest.mark.parametrize("line,expected", [
    ("- 등원 기준 체온: 38℃ 이상이면 등원하지 않음", [("등원 기준 체온", "number", "38℃")]),
    ("- 출발: 09:30 원에서 출발", []),  # 시각 뒤의 '원'은 돈이 아니다
    ("- 개학: 1월 4일(월)", [("개학", "date", "2027-01-04")]),  # 11월 시행 자료의 1월은 다음 해
    ("- 학부모 상담 주간: 2026년 11월 16일(월) ~ 21일(토)", [("학부모 상담 주간", "date", "2026-11-16~2026-11-21")]),
    ("| 12-18(금) | 재롱잔치 | 전체 |", [("재롱잔치", "date", "2026-12-18")])])
def test_dates_and_numbers_are_read_from_list_and_table_lines(line, expected):
    assert facts(line) == expected
