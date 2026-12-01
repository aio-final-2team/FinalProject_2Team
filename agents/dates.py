"""알림장 날짜 표현을 검사 AI가 대조할 수 있는 사실로 풀어 쓴다."""

import re
from datetime import date, timedelta

WEEKDAYS = "월화수목금토일"
RELATIVE = re.compile(r"(?<![가-힣])(?:이번\s*주|다음\s*주)\s*[월화수목금토일]요일|(?<!\d)\d+일\s*뒤|오늘|내일|모레|어제")
ABSOLUTE = re.compile(r"(?<!\d)(1[0-2]|0?[1-9])\s*(?:/|월\s*)(3[01]|[12]\d|0?[1-9])\s*일?(?!\d)")


def dated(value: date) -> str:
    return f"{value.isoformat()}({WEEKDAYS[value.weekday()]})"


def resolve(expression: str, base: date) -> date:
    compact = re.sub(r"\s+", "", expression)
    offsets = {"어제": -1, "오늘": 0, "내일": 1, "모레": 2}
    if compact in offsets:
        return base + timedelta(days=offsets[compact])
    if compact.endswith("일뒤"):
        return base + timedelta(days=int(compact[:-2]))
    week, weekday = re.fullmatch(r"(이번주|다음주)([월화수목금토일])요일", compact).groups()
    monday = base - timedelta(days=base.weekday())
    return monday + timedelta(days=(7 if week == "다음주" else 0) + WEEKDAYS.index(weekday))


def date_facts(note_date: str, memo: str, draft: list[str], activities: str, supplies: str) -> list[str]:
    """상대 날짜가 있을 때만 메모·초안 해석과 일정의 명시 날짜를 전달한다."""
    base = date.fromisoformat(note_date)
    facts = []
    for label, value in [("메모", memo), *(('초안', line) for line in draft)]:
        for match in RELATIVE.finditer(value or ""):
            facts.append(f"{label} '{match.group()}' = {dated(resolve(match.group(), base))}")
    if not facts:
        return []
    for label, value in (("활동", activities), ("준비물", supplies)):
        for match in ABSOLUTE.finditer(value or ""):
            month, day = map(int, match.groups())
            candidates = []
            for year in (base.year - 1, base.year, base.year + 1):
                try:
                    candidates.append(date(year, month, day))
                except ValueError:
                    continue
            if candidates:
                target = min(candidates, key=lambda candidate: abs((candidate - base).days))
                context = value[max(0, match.start() - 18):min(len(value), match.end() + 24)].strip()
                facts.append(f"{label}에 적힌 날짜 '{match.group().strip()}' = {dated(target)} · {context}")
    return facts
