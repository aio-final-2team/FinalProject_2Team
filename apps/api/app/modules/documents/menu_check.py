"""식단의 원문 인용·달력·형식을 대조한다. 어떤 자료가 식단인지는 스케줄 담당이 정한다."""

import re
from datetime import date, timedelta

from agents import menu_book
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_sensitive
from app.core.memory_rules import mask_child_names
from app.core.schedule import school_day

# 날짜처럼 적힌 원문 위치는 빠짐 검사에만 쓴다. 이 목록에서 식사를 만들지 않는다.
DATE = re.compile(r"(?<![\d.])(?:(?:(\d{4})\s*[-./년]\s*)?(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?|(\d{1,2})일)(?!\d)")
MARKS = re.compile(r"[①-⑳]|\d{1,2}")
WEEK = "월화수목금토일"


def numbers(marks):
    if not re.fullmatch(r"[①-⑳\d.,()·\s]*", marks):
        raise ValueError("번호 모양")
    result = [int(m) if m.isascii() else ord(m) - 0x245F for m in MARKS.findall(marks)]
    if any(not 1 <= n <= 99 for n in result) or (marks and not result):
        raise ValueError("번호 범위")
    return result


def source(title, start, chunks, names=()):
    lines, positions = [], {}
    for index, body in [(-1, title), *chunks]:
        if suspicious_chunk(body):
            raise ValueError("자료 확인 필요")
        for offset, raw in enumerate(body.splitlines(), 1):
            if raw.strip():
                n = len(lines)
                lines.append([n, mask_sensitive(mask_child_names(raw, names))])
                positions[n] = dict(chunk=index, line=offset)
    refs = []
    if len(lines) > 1500 or sum(len(line) for _, line in lines) > 48000:
        raise ValueError("자료 크기")
    for n, line in lines:
        for match in DATE.finditer(line):
            refs.append([len(refs), n, match[0].strip()])
    return dict(effective_from=start.isoformat(), lines=lines, date_refs=refs), positions


def _matches_day(token, day, start):
    match = DATE.fullmatch(token)
    if not match:
        return False
    year, month, number, only = match.groups()
    if only:
        return int(only) == day.day and (day.year, day.month) == (start.year, start.month)
    return ((int(month), int(number)) == (day.month, day.day)
            and (int(year) == day.year if year else abs((day - start).days) < 366))


def days(first, last, closed):
    if not 0 <= (last - first).days <= 62:
        raise ValueError("식단 기간")
    for i in range((last - first).days + 1):
        day = first + timedelta(days=i)
        if school_day(day, closed):
            yield day


def _aligned(line, pos, lines, token):
    # 표의 머리와 값이 같은 열인지 확인한다. 줄글에서는 인용 자체를 대조한다.
    if token in line:
        return True
    if "|" not in line:
        return any(token in s for s in lines)
    column = line[:pos].count("|")
    return any(token in s and ("|" not in s or token in (s.split("|") + [""] * (column + 1))[column])
               for s in lines)


def dish(name, marks, line, *, when="", label="", lines=()):
    if "○○" in name or not name.strip() or "|" in name or "\n" in name:
        raise ValueError("음식 이름")
    # 번호가 바로 이 음식에 붙어 있는지 확인한다. 다른 칸의 번호를 빌려올 수 없다.
    pattern = re.escape(name) + r"[ \t,]*" + re.escape(marks) + r"(?![①-⑳\d]|\s*\(\d)"
    if not any(_aligned(line, m.start(), lines, when) and _aligned(line, m.start(), lines, label)
               for m in re.finditer(pattern, line)):
        raise ValueError("음식 원문 확인")
    return dict(name=name, marks=marks, numbers=numbers(marks))


def _foods(row, line, lines):
    try:
        return [dish(name, marks, line, when=row.when, label=row.label, lines=lines)
                for name, marks in row.foods]
    except ValueError:
        return []


def legend_matches(number, name, line):
    # 풀이가 다른 번호의 옆에 있으면 같은 줄이어도 받지 않는다.
    for mark in MARKS.finditer(line):
        if numbers(mark[0]) == [number]:
            before, after = line[:mark.start()], line[mark.end():]
            if (after.lstrip(" |:.=-·)").startswith(name) or
                    ("|" in line and before.rstrip(" |:.=-·(").endswith(name))):
                return True
    return False


def marker(status, reason="", legend=None, **evidence):
    return dict(day=None, meal="", dishes=[], legend=legend or {}, status=status, evidence=dict(reason=reason, **evidence))


def check(data, positions, reading, closed=()):
    lines = dict(data["lines"])
    start = date.fromisoformat(data["effective_from"])
    if not reading.rows and not reading.legend and not {"menu", "legend"}.intersection(reading.kinds):
        return [marker("empty")]
    legend, sources = {}, []
    for number, name, n in reading.legend:
        line = lines.get(n, "")
        if (name not in line or "○○" in name or not legend_matches(number, name, line)
                or legend.get(str(number), name) != name):
            return [marker("unread", "번호 풀이 확인")]
        legend[str(number)] = name
        sources.append(positions[n])
    results, covered = {}, set()
    periods = []
    for first, last, meals in reading.periods:
        if abs((first - start).days) > 366:
            raise ValueError("적용일 확인")
        periods.append((list(days(first, last, closed)), meals))
        covered.update((first, last))
    for r in reading.rows:
        line = lines.get(r.line, "")
        when = r.when.removesuffix("요일")
        if when in WEEK and len(when) == 1:
            ranges = [span for span, meals in periods if r.meal in meals and r.day in span]
            dates = [d for span in ranges for d in span if d.weekday() == WEEK.index(when)]
            if not ranges and 0 <= (r.day - start).days < 7 and r.day.weekday() == WEEK.index(when):
                dates = [r.day]
        else:
            dates = [r.day] if _matches_day(r.when, r.day, start) else []
        dishes = _foods(r, line, lines.values()) if dates and line else []
        for day in dates or [r.day]:
            covered.add(day)
            key = day, r.meal
            item = results.setdefault(key, dict(day=day, meal=r.meal, dishes=[], legend=legend,
                                                evidence=dict(lines=[]), status="pending"))
            if not dishes or any(p["n"] == r.line for p in item["evidence"]["lines"]):
                item.update(status="unread")
            item["evidence"]["lines"].append(dict(n=r.line, **positions.get(r.line, {}), when=r.when,
                                                   label=r.label, quote=line))
            item["dishes"].extend(dishes)
    for span, meals in periods:
        for day in span:
            for meal in meals:
                results.setdefault((day, meal), dict(day=day, meal=meal, status="unread", legend=legend,
                                                     dishes=[], evidence=dict(reason="등원일 빈칸")))
    unused = [dict(positions[n], token=t) for i, n, t in data["date_refs"] if i not in reading.other_dates
              and not any(_matches_day(t, d, start) for d in covered)]
    rows = list(results.values())
    if unused or ("menu" in reading.kinds and not rows) or ("legend" in reading.kinds and not legend):
        rows.append(marker("unread", "원문 날짜·끼니·풀이 확인", legend, unused=unused, sources=sources))
    elif legend:
        rows.append(marker("pending", legend=legend, sources=sources, standalone=not rows))
    return rows or [marker("unread", "식단 확인")]


def extract(title, start, chunks, closed=(), names=(), *, model=None):
    data, positions = source(title, start, chunks, names)
    return check(data, positions, menu_book.read(data, model=model), closed)
