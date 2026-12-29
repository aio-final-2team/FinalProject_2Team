"""알림장 날짜 표현을 검사 AI가 대조할 수 있는 사실로 풀어 쓴다."""

import re
from datetime import date, timedelta

from app.core.schedule import closed_on, next_school_day, school_day

WEEKDAYS = "월화수목금토일"
RELATIVE = re.compile(r"(?<![가-힣])(?:이번\s*주|다음\s*주)\s*[월화수목금토일]요일|(?<!\d)\d+일\s*뒤|오늘|내일|모레|어제")
ABSOLUTE = re.compile(r"(?<!\d)(1[0-2]|0?[1-9])\s*(?:/|월\s*)(3[01]|[12]\d|0?[1-9])(?:\s*일)?(?!\d)")


def dated(value: date) -> str:
    return f"{value.isoformat()}({WEEKDAYS[value.weekday()]})"


def as_spans(closed_spans) -> list[tuple[date, date | None]]:
    """저장본에서 온 날짜 글자를 날짜로 바꾼 쉬는 날 구간."""
    return [tuple(date.fromisoformat(day) if isinstance(day, str) else day for day in span) for span in closed_spans or []]


def calendar(note_date: date | str, closed_spans=None, days=14) -> list[str]:
    """쓴 날 다음 날부터 원이 여는지를 하루씩 적는다. 글의 '내일'·'금욜'이 어느 날이고 쉬는 날인지는 AI가 이 표에서 찾는다."""
    base, spans = date.fromisoformat(str(note_date)), as_spans(closed_spans)
    following = next_school_day(base, spans)
    days = max(days, (following - base).days)
    return [f"{dated(day)} {'여는 날' if school_day(day, spans) else '쉬는 날'}{' · 다음 등원일' if day == following else ''}"
            for day in (base + timedelta(days=n) for n in range(1, days + 1))]


def closed_ahead(note_date: date | str, closed_spans=None, *, weekends=True) -> list[date]:
    """다음 등원일 전에 끼어 있는 쉬는 날. weekends=False면 원 일정의 휴원·방학이 낀 때만 돌려준다."""
    base, spans = date.fromisoformat(str(note_date)), as_spans(closed_spans)
    skipped = [base + timedelta(days=n) for n in range(1, (next_school_day(base, spans) - base).days)]
    return skipped if weekends or any(closed_on(day, spans) for day in skipped) else []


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


def nearest(month: int, day: int, base: date) -> date:
    """연도 없는 날짜를 기준일에서 가장 가까운 해로 읽는다. 없는 날짜면 ValueError."""
    year = min((base.year - 1, base.year, base.year + 1), key=lambda y: abs((date(y, month, min(day, 28)) - base).days))
    return date(year, month, day)


def without_year(month: int, day: int, today: date, since: date | None = None, weekday: str | None = None) -> date:
    """문서의 날짜는 시행일 뒤로 읽고, 오늘과 가까운 해의 요일만 맞으면 그 해로 읽는다. 시행일이 없으면 오늘 기준."""
    close = nearest(month, day, today)
    if not since or WEEKDAYS[close.weekday()] == weekday:
        return close
    return date(since.year + (month < since.month), month, day)


def date_facts(note_date: str, memo: str, draft: list[str], activities: str, supplies: str,
               *, today: date | None = None, next_school_day: str | None = None,
               closed_spans: list[tuple[date | str, date | str | None]] | None = None) -> list[str]:
    """상대 날짜가 있을 때만 메모·초안 해석과 일정의 명시 날짜를 전달한다."""
    base = date.fromisoformat(note_date)
    facts = []
    for label, value in [("메모", memo), *(('초안', line) for line in draft)]:
        for match in RELATIVE.finditer(value or ""):
            facts.append(f"{label} '{match.group()}' = {dated(resolve(match.group(), base))}")
    has_relative_dates = bool(facts)
    if next_school_day and date.fromisoformat(next_school_day) > base + timedelta(days=1):
        spans = [(date.fromisoformat(start) if isinstance(start, str) else start,
                  date.fromisoformat(end) if isinstance(end, str) else end) for start, end in (closed_spans or [])]
        tomorrow = base + timedelta(days=1)
        following = date.fromisoformat(next_school_day)
        closure = closed_on(tomorrow, spans) or (tomorrow.weekday() < 5 and not school_day(tomorrow, spans))
        skipped_days = [tomorrow + timedelta(days=i) for i in range((following - tomorrow).days)]
        skipped_closure = any(closed_on(day, spans) or (day.weekday() < 5 and not school_day(day, spans))
                              for day in skipped_days)
        if closure:
            facts.append(f"내일 {dated(tomorrow)}는 휴원일이에요.")
        elif tomorrow.weekday() >= 5:
            facts.append(f"내일 {dated(tomorrow)}은 원이 쉬는 주말이에요.")
        if skipped_closure and not closure:
            closure_day = next(day for day in skipped_days
                               if closed_on(day, spans) or (day.weekday() < 5 and not school_day(day, spans)))
            facts.append(f"확인된 휴원일은 {dated(closure_day)}이에요.")
        if closure or tomorrow.weekday() >= 5 or skipped_closure:
            facts.append(f"다음 등원일은 {dated(following)}이에요.")
    if not facts and today is None:
        return []
    for label, value in ((("활동", activities), ("준비물", supplies)) if has_relative_dates else ()):
        for match in ABSOLUTE.finditer(value or ""):
            month, day = map(int, match.groups())
            try:
                target = nearest(month, day, base)
            except ValueError:
                continue
            context = value[max(0, match.start() - 18):min(len(value), match.end() + 24)].strip()
            facts.append(f"{label}에 적힌 날짜 '{match.group().strip()}' = {dated(target)} · {context}")
    if today is not None:
        for label, value in (("메모", memo), *(('초안', line) for line in draft)):
            for match in ABSOLUTE.finditer(value or ""):
                raw = match.group().strip()
                tail = (value or "")[match.end():match.end() + 12]
                explicit = "월" in raw or raw.endswith("일") or bool(
                    re.match(r"\s*(?:까지|\([월화수목금토일]\))", tail))
                month, day = map(int, match.groups())
                try:
                    target = nearest(month, day, base)
                except ValueError:
                    continue
                if target < today:
                    if explicit:
                        facts.append(f"{label}에 적힌 날짜 '{raw}' = {dated(target)} · 오늘({dated(today)})보다 앞이에요")
                    else:
                        facts.append(f"{label}의 '{raw}'이 날짜라면 {dated(target)} · 오늘({dated(today)})보다 앞이에요")
    return facts
