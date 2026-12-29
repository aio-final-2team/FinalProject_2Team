"""옛 행사 점검이 행사 이름과 날짜 줄을 찾는 규칙이에요. 행사 점검을 걷어 낼 때 같이 지워요."""

import re

# 항목 이름으로 쓰기엔 너무 일반적인 목록 머리. 이때는 문서 제목을 항목 이름으로 쓴다
_GENERIC_LABELS = {"일시", "날짜", "기간", "일정", "때"}
# 문서 정보 줄이라 사실로 보지 않는 목록 머리
_META_LABELS = {"시행일", "대상 반", "기준일", "담당 교사 ID"}

_BULLET = re.compile(r"^\s*[-*]\s+(?P<label>[^:：]{1,30})[:：]\s*(?P<rest>.+)$")
_TABLE_ROW = re.compile(r"^\|(?P<cells>.+)\|\s*$")
_PAREN = re.compile(r"\([^)]*\)")


def normalize_label(label: str) -> str:
    """'**12월 재롱잔치 초대장**' → '재롱잔치'. 같은 행사를 같은 이름으로 맞춘다.

    '2학기 개학'처럼 다른 행사를 가리키는 말은 지우지 않는다('개학'과 다름)."""
    s = label.replace("*", "")
    s = _PAREN.sub("", s)
    s = re.sub(r"^\s*\d{1,2}월\s*", "", s)
    s = re.sub(r"^\s*만\s*\d세반?\s*", "", s)
    s = re.sub(r"\s*(안내문|안내|초대장)\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip()
