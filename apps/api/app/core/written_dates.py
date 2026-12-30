"""글에 적힌 날짜를 달력의 날로 바꾼다. 상담 희망 날짜를 읽는 곳들이 같이 쓴다."""

import re
from datetime import date

FULL_KO = re.compile(r"(?P<y>\d{4})년\s*(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일")
_MONTH_DAY_KO = re.compile(r"(?<![\d년])(?P<m>\d{1,2})월\s*(?P<d>\d{1,2})일")
_DAY_ONLY_KO = re.compile(r"(?<![\d월])(?P<d>\d{1,2})일")
ISO = re.compile(r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})")
_MM_DD = re.compile(r"(?<![\d-])(?P<m>\d{1,2})-(?P<d>\d{2})(?![\d-])")


DATE = re.compile(r"(?<!\d)(?:(\d{4})[-./년]\s*)?(\d{1,2})[-./월]\s*(\d{1,2})(?!\d)일?"
                  r"(?:\s*(?:\(([월화수목금토일])(?:요일)?\)|([월화수목금토일])요일))?")

def date_span(text: str, base: date) -> str | None:
    """글에서 첫 날짜(와 '~' 뒤 끝 날짜)를 찾아 'YYYY-MM-DD' 또는 '시작~끝'으로 돌려준다."""
    start_text, tilde, end_text = text.partition("~")
    start = first_date(start_text, base, None)
    if start is None:
        return None
    if tilde:
        end = first_date(end_text, base, start)
        if end is not None:
            return f"{start.isoformat()}~{end.isoformat()}"
    return start.isoformat()


def first_date(text: str, base: date, start: date | None) -> date | None:
    candidates: list[tuple[int, date]] = []
    for m in FULL_KO.finditer(text):
        candidates.append((m.start(), safe_date(int(m["y"]), int(m["m"]), int(m["d"]))))
    for m in ISO.finditer(text):
        candidates.append((m.start(), safe_date(int(m["y"]), int(m["m"]), int(m["d"]))))
    for m in _MONTH_DAY_KO.finditer(text):
        candidates.append((m.start(), infer_year(int(m["m"]), int(m["d"]), base)))
    for m in _MM_DD.finditer(text):
        if not _inside_iso(text, m.start()):
            candidates.append((m.start(), infer_year(int(m["m"]), int(m["d"]), base)))
    if start is not None:  # '11월 16일 ~ 20일'의 끝 날짜
        for m in _DAY_ONLY_KO.finditer(text):
            candidates.append((m.start(), safe_date(start.year, start.month, int(m["d"]))))
    found = [(pos, d) for pos, d in candidates if d is not None]
    return min(found)[1] if found else None


def _inside_iso(text: str, pos: int) -> bool:
    return any(m.start() <= pos < m.end() for m in ISO.finditer(text))


def infer_year(month: int, day: int, base: date) -> date | None:
    """연도가 없는 날짜는 시행일 기준. 시행일보다 앞선 달이면 다음 해로 본다(11월 문서의 '1월')."""
    year = base.year + 1 if month < base.month else base.year
    return safe_date(year, month, day)


def safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None
