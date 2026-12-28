"""학부모 응답에만 쓸 자료 제목을 만듭니다."""

from datetime import date


TYPE_LABELS = {
    "notice": "가정통신문",
    "menu": "식단표",
    "schedule": "일정",
    "policy": "운영 규정",
    "consult_timetable": "상담 시간표",
    "law": "법령",
    "public_data": "공공 자료",
}


def public_title(doc_type: str, effective_from: date | None) -> str:
    label = TYPE_LABELS.get(doc_type, "자료")
    if effective_from is None:
        return label
    return f"{label} · {effective_from.month}/{effective_from.day}"
