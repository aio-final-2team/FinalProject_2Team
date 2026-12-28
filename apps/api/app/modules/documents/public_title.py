"""학부모 응답에만 쓸 자료 제목과, 올릴 때 정하는 공통 제목을 만듭니다."""

import unicodedata
from datetime import date
from pathlib import PurePath

from app.core.constants import MAX_DISPLAY_TITLE

TYPE_LABELS = {
    "notice": "가정통신문",
    "menu": "식단표",
    "schedule": "일정",
    "policy": "운영 규정",
    "consult_timetable": "상담 시간표",
    "law": "법령",
    "public_data": "공공 자료",
}


def new_display_title(typed: str | None, filename: str) -> str:
    """새 자료의 공통 제목. 사람이 적지 않았으면 파일 이름에서 확장자를 뺀 글이에요."""
    stem = unicodedata.normalize("NFC", PurePath(filename).stem)  # 맥이 보낸 파일 이름은 자모가 풀려 있어요
    return (typed or "").strip() or stem.strip()[:MAX_DISPLAY_TITLE].strip() or "자료"


def public_title(doc_type: str, effective_from: date | None) -> str:
    label = TYPE_LABELS.get(doc_type, "자료")
    if effective_from is None:
        return label
    return f"{label} · {effective_from.month}/{effective_from.day}"
