"""자료에 적힌 일정을 원문·달력과 대조한다. 무엇이 행사고 쉬는 날인지는 스케줄 담당이 정한다."""

import re
from datetime import date, timedelta
from time import monotonic
from uuid import uuid4

from agents import event_book, event_confirm, event_match
from agents.llm import ModelError
from app.core.calendar import CLOSED_MAX_DAYS
from app.modules.documents.menu_check import DATE, WEEK, _matches_day, source

# 달 없이 '19(금)', '30 일 ( 화 )', '(11.금)'처럼 요일을 붙인 날도 날짜 꼴이다
SHORT_DATE = re.compile(r"(?<![\d.])(\d{2})\.\s?(\d{1,2})\.\s?(\d{1,2})(?!\.?\d)")
# '4. 10월 23일'의 4는 순서 번호라 4월 10일로 읽지 않는다
NUMBERED_MONTH = r"(?!\d{1,2}\.(?:\s+\d{1,2}\s*|\d{1,2})월(?!요일))"
TOKEN = re.compile(SHORT_DATE.pattern + "|" + NUMBERED_MONTH + "(?:" + DATE.pattern + r")(?!\.\d)|(?<![\d./:-])\d{1,2}(?=\s*일?\s*\(\s*[월화수목금토일]\s*\)|\.[월화수목금토일](?![가-힣]))")
GRID_DAY = re.compile(r"(?<=\| )\d{1,2}(?=<br>)")  # 달력 표에서 글이 적힌 날의 칸
WEEKDAY = re.compile(r"\s*[.일]?\s*(?:\(([월화수목금토일])(?:요일)?\)|([월화수목금토일])요일)|\.([월화수목금토일])(?![가-힣])")
MONTH = re.compile(r"(\d{1,2})\s*월(?!요일)")
TITLE_MONTH = re.compile(r"(\d{1,2})\s*월|(?<!\d)\d{4}[-./](\d{1,2})(?!\d)")
MAX_LINES, MAX_CHARS, MAX_REFS, MAX_PARTS = 80, 8000, 40, 20
TITLE, QUOTE, GRID_DAYS = 100, 300, 92


def _numbers(token):
    """(연도, 달, 날) 글자. 안 적힌 칸은 None이다."""
    if match := SHORT_DATE.fullmatch(token):
        return match.groups()
    match = DATE.fullmatch(token)
    year, month, day, only = match.groups() if match else (None, None, None, token)
    return year, month, day or only


def _possible(token, start):
    """달력에 있을 수 있는 숫자인지. 37.5나 13-20은 어느 달에도 없어서 묻지 않는다."""
    year, month, day = _numbers(token)
    return (1 <= int(day) <= 31 and (not month or 1 <= int(month) <= 12)
            and (not year or len(year) != 2 or int(year) in {(start.year + n) % 100 for n in (-1, 0, 1)}))


def _parts(title, lines, start, *, at_headings=True):
    """긴 자료는 줄에서 나눈다. 묶음의 뒤쪽 절반에 새 제목이 있으면 그 앞에서 끊어, 어느 반 안내인지 적힌 머리와 그 아래 줄을 함께 보낸다.
    그런 제목이 없으면 찬 자리에서 끊고, 제목과 표 머리는 다음 묶음에도 보낸다."""
    def dated(rows):
        return sum(_possible(m[0].strip(), start) for _, line in rows for m in TOKEN.finditer(line))

    part, head, size, dates = [], [], 0, 0
    for n, line in lines:
        head = [*head, [n, line]] if line.lstrip().startswith("|") else []
        more = dated([(n, line)])
        if part and (len(part) + 2 > MAX_LINES or size + len(line) > MAX_CHARS or dates + more > MAX_REFS):
            here = line.startswith("## ")
            cut = 0 if here or not at_headings else max((i for i, (_, text) in enumerate(part) if text.startswith("## ") and 2*i >= len(part)), default=0)
            yield [title, *(part[:cut] if cut else part)]
            part = part[cut:] if cut else [pair for pair in head[:2] if pair[0] != n]
            size, dates = sum(len(text) for _, text in part), dated(part)
        part.append([n, line])
        size, dates = size + len(line), dates + more
    yield [title, *part]


def _joined(lines, n):
    here, after = lines.get(n, ""), lines.get(n + 1, "")
    return "".join((here + ("" if here.rstrip().endswith("|") or after.lstrip().startswith("|") else after)).split())


def _weekday(line, text, token):
    """원문 글자(text) 안의 날짜(token) 바로 뒤에 적힌 요일."""
    line, text, token = ("".join(part.split()) for part in (line, text, token))
    at = line.find(text)
    found = WEEKDAY.match(line, at + text.find(token) + len(token)) if at >= 0 else None
    return found and next(filter(None, found.groups()))


def _on(token, day, start, months):
    """날짜 글자의 숫자가 그 날인지. 날만 적혀 있으면 달은 months 안이어야 한다."""
    year, month, number = _numbers(token)
    if year and len(year) == 2:
        return (_possible(token, start) and abs(day.year - start.year) <= 1
                and (day.year % 100, day.month, day.day) == tuple(map(int, (year, month, number))))
    if month:
        return _matches_day(token, day, start)
    return int(number) == day.day and day.month in months and abs((day - start).days) < 400


def _bare(number, text):
    """날 숫자가 다른 수의 일부가 아니라 따로 적혀 있는지."""
    return re.search(r"(?<![\d./:-])" + number + r"(?![\d./:-])", text)


def _same_cell(name, number, line):
    return any(name in cell and _bare(number, cell) for cell in line.split("|"))


def _grid_month(day, title, start, end):
    """날 숫자만 적힌 칸의 달. 자료가 한 달치면 "sure", 다른 달일 수 있으면 "ask", 자료가 말하지 않는 달이면 None이다."""
    named = {int(m[1] or m[2]) for m in TITLE_MONTH.finditer(title)}
    if named and day.month not in named or not -31 <= (day - start).days <= GRID_DAYS:
        return None
    alone = named <= {start.month} and (not end or (end.year, end.month) == (start.year, start.month))
    return "sure" if alone and day >= start and (day.year, day.month) == (start.year, start.month) else "ask"


def _doubt(event, events, lines, start, end):
    """글자와 달력만으로는 이름과 날짜가 짝인지 알 수 없어 원문을 다시 읽어야 하는 일."""
    line = lines[event.name_line]
    if event.name not in line or _far(event, events, lines, start):
        return True
    if re.fullmatch(r"[0-9]{1,2}", event.last_text) and (
            _grid_month(event.last, lines[0], start, end) != "sure"
            or not any(_same_cell(event.name, event.last_text, text) for text in lines.values())):
        return True
    return bool(re.fullmatch(r"[0-9]{1,2}", event.when)) and (
        _grid_month(event.first, lines[0], start, end) != "sure"
        or event.name_line != event.when_line or not _same_cell(event.name, event.when, line))


def _dated(event, lines, start, months, end):
    """원문이 이 날을 말하지 않는 까닭. '옮김'이면 AI에게 다시 묻고, 나머지는 사람에게 묻는다."""
    line, tokens = _joined(lines, event.when_line), [m[0].strip() for m in TOKEN.finditer(event.when)]
    if not tokens and re.fullmatch(r"[0-9]{1,2}", event.when):
        # 표의 칸이 풀려 숫자만 늘어선 줄은 어느 숫자가 이 일의 날인지 아무도 알 수 없다
        row = lines[event.when_line]
        if "|" not in row and event.name_line != event.when_line and len(re.findall(r"(?<!\d)\d{1,2}(?!\d)", row)) > 1:
            return "달력의 칸이 풀려 어느 날의 일인지 확인해 주세요"
        if any(int(y) != event.first.year for y in re.findall(r"(?<!\d)(\d{4})(?:년|[-./])", lines[0])):
            return "날 숫자만 있어 어느 연월인지 확인해 주세요"
        if (not _bare(event.when, lines[event.when_line]) or event.first.day != int(event.when)
                or not _grid_month(event.first, lines[0], start, end)):
            return "옮김"
        tokens = [event.when]
    if not tokens:
        month = MONTH.search(event.when)
        if event.weekdays and month and event.last and {event.first.month, event.last.month} == {int(month[1])}:
            return None
        return "몇 월 며칠인지 숫자로 적혀 있지 않아요"
    if not _on(tokens[0], event.first, start, months):
        return "옮김"
    if not event.weekdays and (weekday := _weekday(line, event.when, tokens[0])) and weekday != WEEK[event.first.weekday()]:
        return "날짜와 요일이 달력과 맞지 않아요", True
    return None


def _ends(event, lines, start, end):
    if event.last is None:
        return None
    if not 0 <= (event.last - event.first).days <= 366:
        return "옮김"
    if re.fullmatch(r"[0-9]{1,2}", event.last_text):
        return None if (event.last.day == int(event.last_text) and _grid_month(event.last, lines[0], start, end)
                        and any("|" in line and _bare(event.last_text, line) for line in lines.values())) else "옮김"
    text, joined = "".join(event.last_text.split()), [_joined(lines, n) for n in lines]
    if not any(text and text in line for line in joined):
        return "옮김"
    tokens = [m[0].strip() for m in TOKEN.finditer(text)]
    near = {event.first.month, (event.first + timedelta(days=31)).month}
    for token in tokens:
        if _on(token, event.last, start, near):
            weekday = next((w for line in joined if (w := _weekday(line, text, token))), None)
            return ("끝나는 날짜와 요일이 달력과 맞지 않아요", True) if weekday and weekday != WEEK[event.last.weekday()] else None
    # '1박 2일', '3일간'은 날짜가 아니라 날수다
    if (event.last - event.first).days + 1 in map(int, re.findall(r"\d+", text)):
        return None
    return "옮김" if tokens else "끝나는 날이 숫자로 적혀 있지 않아요"


def _problem(event, lines, start, months, rooms, end):
    if event.name_line not in lines:
        return f"{event.name_line}번에 이 이름의 줄 번호가 없다", event.name
    when = "".join(event.when.split())
    at, digit = _joined(lines, event.when_line).find(when), re.search(r"\d", when)
    if (event.when_line not in lines or at < 0
            or at + (digit.start() if digit else 0) >= len("".join(lines[event.when_line].split()))):
        return f"{event.when_line}번 줄에 이 날짜 글자가 그대로 없다", event.when
    if abs((event.first - start).days) > 400:
        return "적용 시작일과 너무 멀다", str(event.first)
    if (why := _dated(event, lines, start, months, end)) == "옮김":
        return "first가 when에 적힌 날과 다르다", str(event.first)
    if not why and (why := _ends(event, lines, start, end)) == "옮김":
        return "last가 last_text에 적힌 날과 다르거나 last_text가 원문에 없다", f"{event.last} {event.last_text}"
    if not why and event.kind == "closed":
        if rooms:
            why = "반 자료에 적힌 휴원이에요. 원 전체가 쉬는 날이면 원장님이 원 일정에서 정해 주세요"
        elif event.last and (event.last - event.first).days >= CLOSED_MAX_DAYS:
            why = f"쉬는 날이 {CLOSED_MAX_DAYS}일보다 길어요"
    return None, why


def _far(event, events, lines, start):
    """이름과 날짜가 다른 줄에 있고 그 사이에 다른 날짜나 다른 일의 이름이 있으면 짝을 다시 본다."""
    if event.name_line == event.when_line:
        return False
    low, high = sorted((event.name_line, event.when_line))
    between = [lines[n] for n in range(low, high + 1) if n in lines]
    dates = [m[0] for line in between for m in TOKEN.finditer(line) if _possible(m[0].strip(), start)]
    return len(dates) > 1 + bool(event.last_text and TOKEN.search(event.last_text)) or any(
        other.id != event.id and other.name != event.name and low <= other.name_line <= high for other in events)


def _expand(event):
    """매주 하는 일을 회마다 한 줄로 펼친다. 펼친 줄은 묶음 번호가 같다."""
    if not event.weekdays or not event.last or set(WEEK[:5]) <= set(event.weekdays):
        return [(event.first, event.last if event.last != event.first else None)], {}
    days = [event.first + timedelta(days=n) for n in range((event.last - event.first).days + 1)]
    weekly = dict(series=str(uuid4()), weekdays=sorted(set(event.weekdays), key=WEEK.index),
                  first=str(event.first), last=str(event.last))
    spans = [(day, None) for day in days if WEEK[day.weekday()] in event.weekdays]
    return spans or [(event.first, event.last)], weekly if spans else dict(reason="요일과 기간이 맞지 않아요")


def _row(event, day, last, status, positions, lines, more):
    n = event.when_line if event.when_line in lines else event.name_line
    return dict(title=event.name[:TITLE], date=day, end_date=last, closed=event.kind == "closed",
                kind="event" if event.kind == "event" else "period", status=status, key=event.id,
                evidence=dict(positions.get(n, {}), quote=lines.get(n, "")[:QUOTE], when=event.when,
                              **({"until": event.last_text} if event.last and event.last_text else {}), **more))


def _left(ref, lines, positions, start, event=None):
    """행사인지 아닌지 답을 받지 못한 날짜. 날은 사람이 고치기 쉽게 가장 그럴듯한 날로 둔다."""
    n, token = ref
    line = lines[n]
    # 달을 안 적은 날은 적힌 요일이 맞고, 그 일이 있는 달(모르면 적용 시작일의 달)부터 가까운 날로 짐작한다
    near, weekday = event.first if event else start, _weekday(line, token, token)
    days = [d for d in (start + timedelta(days=i) for i in range(-31, 366)) if _on(token, d, start, range(1, 13))]
    day = min(days, key=lambda d: (bool(weekday) and weekday != WEEK[d.weekday()], d < near.replace(day=1), abs(d - near)), default=start)
    return dict(title=(event.name if event else line.strip(" |-*#"))[:TITLE] or token, date=day, end_date=None, closed=False, kind="event",
                status="unread", key=None, evidence=dict(positions[n], quote=line[:QUOTE], when=token,
                              reason="이 날에도 하는 일인지 확인해 주세요" if event else "일정인지 확인해 주세요"))


def _told(ref, spans, start, months):
    """이 날짜를 이은 일에 그 날의 줄이 있는지. 줄이 적은 바로 그 글자는 _problem이 따로 맞춰 보므로 여기서는 있는 것으로 본다."""
    n, token = ref
    for event, days in spans:
        first, until = (next((m[0].strip() for m in TOKEN.finditer(text)), "") for text in (event.when, event.last_text))
        if token == until or token == first and n == event.when_line or any(
                _on(token, day, start, months) for day in (event.first, event.last) if day):
            return True
        if any(_on(token, begin + timedelta(days=i), start, months)
               for begin, end in days for i in range(min(((end or begin) - begin).days, 366) + 1)):
            return True
    return False


def _check(events, dates, wrong, refs, lines, positions, start, months, rooms, end):
    """(장부에 넣을 줄들, 다시 물을 칸들, 짝을 확인할 행사들)."""
    rows, wrong, ids = [], list(wrong), {event.id for event in events}
    days, told = {}, {}
    for event in events:
        days.setdefault(event.id, set()).add((event.first, event.last, tuple(event.weekdays)))
    far = []
    for i, event in enumerate(events):
        problem, why = _problem(event, lines, start, months, rooms, end)
        why, calendar_mismatch = why if isinstance(why, tuple) else (why, False)
        if problem:
            wrong.append([f"events.{i}", problem, why])
            why = "원문과 맞춰 보지 못했어요"
        elif not why and _doubt(event, events, lines, start, end):
            far.append(event)
        spans, weekly = _expand(event) if not why else ([(event.first, event.last)], {})
        told.setdefault(event.id, []).append((event, spans))
        why = why or weekly.get("reason")
        extra = weekly | (dict(reason=why, calendar_mismatch=calendar_mismatch) if why else {})
        rows += [_row(event, day, last, "unread" if why else "pending", positions, lines, extra) for day, last in spans]
    for number, ref in refs.items():
        if number not in dates or dates[number] is not None and dates[number] not in ids:
            wrong.append([f"date_refs {number}", "이 날짜가 무엇인지 답이 없거나 그 id의 행사가 없다", ref[1]])
            rows.append(_left(ref, lines, positions, start))
        elif dates[number] is not None and not _told(ref, told[dates[number]], start, months):
            event = told[dates[number]][0][0]
            wrong.append([f"date_refs {number}", f"이 날짜를 id {dates[number]} '{event.name}'에 이었는데 events에 그 일의 이 날 줄이 없다. "
                          "이 날도 그 일을 하는 날이면 이 날의 줄을 더 적고, 따로 챙길 날이 아니면 other_dates에, 날짜가 아니면 not_dates에 적는다", ref[1]])
            rows.append(_left(ref, lines, positions, start, event))
    multiple = {key: [e for e in events if e.id == key] for key, spans in days.items() if len(spans) > 1}
    return rows, wrong, [e for e in far if e.id not in multiple], multiple


def _merged(rows):
    """같은 일을 같은 날로 여러 줄에 적은 것은 한 줄이다. 읽힌 줄을 앞세운다."""
    kept = {}
    for row in sorted(rows, key=lambda row: (not row["evidence"].get("calendar_mismatch"), row["status"] != "pending")):
        kept.setdefault((row["title"].replace(" ", ""), row["date"], row["end_date"]), row)
    seen, result = set(), []
    for row in kept.values():
        key = row["key"], row["date"], row["end_date"]
        if row["key"] is None or key not in seen:
            result.append(row)
        seen.add(key)
    return sorted(result, key=lambda row: (row["date"], row["evidence"].get("chunk", 0), row["evidence"].get("line", 0)))


def _pairs(far, multiple, lines, model):
    """떨어진 짝과 여러 날짜를 묶음당 한 부름에 확인한다. 답이 없으면 통과시키지 않는다."""
    def detail(event):
        return dict(name=event.name, date=str(event.first), end_date=event.last and str(event.last),
                    name_line=event.name_line, when_line=event.when_line,
                    **({"weekdays": event.weekdays} if event.weekdays else {}),
                    kind={"event": "하는 날", "period": "내거나 신청하는 기한·이어지는 기간", "closed": "쉬는 날"}[event.kind])

    meaning = "이 이름이 원문에 적힌 일을 맞게 부르고, 그 일의 챙길 날이 적힌 날짜인가요? "
    meaning += "기한은 행사가 열리는 날이 아니라 내거나 신청하는 마지막 날로, 기간은 시작·끝날로 확인해요."
    questions = []
    for i, event in enumerate(far):
        questions.append(dict(id=i, **detail(event), question=meaning))
    for events in multiple.values():
        dates = list(dict.fromkeys((str(e.first), str(e.last) if e.last else None) for e in events))
        questions.append(dict(id=len(questions), dates=dates, events=[detail(e) for e in events],
                              question=meaning + " 이름이 맞고 적힌 날짜·기간마다 각각 해당하면 예(하는 날이든 쉬거나 하지 않는 기간이든), "
                              "하루나 한 기간인데 날짜가 엇갈렸으면 아니오예요. "
                              "비가 올 때 미루는 날이나 바뀌기 전 날짜처럼 둘 중 하나만 맞아도 아니오예요."))
    try:
        yes = event_book.confirm(questions, lines=[[n, line] for n, line in lines.items()], model=model)
    except (ModelError, TimeoutError):
        yes = set()
    return ({(e.id, e.when) for i, e in enumerate(far) if i not in yes},
            {key for i, key in enumerate(multiple, len(far)) if i not in yes})


def _weekly(rows, lines, start, months, model):
    """요일만 적힌 되풀이 중 늘 하는 생활(수업·버스 시간표 등)은 달력에 싣지 않는다. 모르면 한 줄로 사람에게 묻는다."""
    groups = {}
    for row in rows:
        if series := row["evidence"].get("series"):
            groups.setdefault(series, []).append(row)
    # 원이 그날들을 하나하나 적었으면 달력에 올린 날이다. 요일에서 우리가 펼친 날만 묻는다.
    tokens = [m[0].strip() for line in lines.values() for m in TOKEN.finditer(line)]
    groups = {series: days for series, days in groups.items()
              if not all(any(_on(token, row["date"], start, months) for token in tokens)
                         or any(_same_cell(row["title"], str(row["date"].day), line) for line in lines.values() if "|" in line) for row in days)}
    if not groups:
        return rows
    firsts = [days[0] for days in groups.values()]
    weekly = [dict(id=i, name=row["title"], **{key: row["evidence"][key] for key in ("weekdays", "first", "last")})
              for i, row in enumerate(firsts)]
    listed = [[str(row["date"]), row["title"]] for row in rows if "series" not in row["evidence"] and row["status"] == "pending"]
    try:
        special = event_book.special(weekly, listed=listed, lines=[[n, line] for n, line in lines.items()], model=model)
    except (ModelError, TimeoutError):
        special = {}
    known = {series: special.get(i) for i, series in enumerate(groups)}
    kept = [row for row in rows if known.get(row["evidence"].get("series"), True)]
    for row in (row for row, answer in zip(firsts, known.values()) if answer is None):
        at = row["evidence"]
        kept.append(dict(row, date=date.fromisoformat(at["first"]), end_date=date.fromisoformat(at["last"]), status="unread",
                         evidence={k: v for k, v in at.items() if k not in ("series", "weekdays", "first", "last")}
                         | dict(reason="늘 하는 일인지, 이 기간에만 있는 일인지 확인해 주세요")))
    return kept


def _read(part, start, positions, months, rooms, model, until, stats, end):
    lines = dict(part)
    refs = {}
    for n, line in part:
        for match in TOKEN.finditer(line):
            if _possible(match[0].strip(), start):
                refs[len(refs)] = (n, match[0].strip())
    asked = dict(refs)
    # 글이 적힌 달력 칸도 무엇이었는지 묻는다. 묻지 않으면 빠뜨려도 흔적이 없다. 답이 없다고 사람을 부르지는 않는다.
    asked |= {len(refs) + i: cell for i, cell in enumerate((n, m[0]) for n, line in part for m in GRID_DAY.finditer(line))}
    data = dict(effective_from=str(start), lines=part, date_refs=[[i, n, token] for i, (n, token) in asked.items()])

    def ask(problems=()):
        before = monotonic()
        if before > until:
            raise TimeoutError("일정 읽기 시간 초과")
        try:
            answer = event_book.read(data, model=model, problems=problems)
        finally:
            stats["seconds"].append(round(monotonic() - before, 3))
        return _check(*answer, refs, lines, positions, start, months, rooms, end)

    def good(rows):
        return {(row["title"], row["date"]) for row in rows if row["status"] == "pending"}

    lost = []
    rows, wrong, far, multiple = ask()
    if wrong:
        stats["reasked"] += 1
        try:
            again = ask(wrong[:20])
            # 고치지 않고 지운 답은 쓰지 않는다. 같은 날을 한 줄로 묶어 고친 것은 지운 것이 아니다.
            if len({day for _, day in good(again[0])}) >= len({day for _, day in good(rows)}):
                # 처음에 바르게 읽은 날이 다시 받은 답에 없으면 말없이 빠뜨리지 않고 사람에게 묻는다
                lost = [dict(row, key=None, status="unread", evidence=dict(row["evidence"], reason="일정인지 확인해 주세요"))
                        for row in rows if row["status"] == "pending" and "series" not in row["evidence"]
                        and not any(one["date"] <= row["date"] <= (one["end_date"] or one["date"]) for one in again[0])]
                rows, wrong, far, multiple = again
        except (ModelError, TimeoutError):
            if not rows:
                raise
    if any(not where for where, *_ in wrong):  # 두 번 다 답을 통째로 못 받았다
        raise ValueError("일정 읽기 답의 꼴이 틀려요")
    rows = _weekly(rows, lines, start, months, model)
    left = {(row["key"], row["evidence"]["when"]) for row in rows}
    far = [event for event in far if (event.id, event.when) in left]
    multiple = {key: events for key, events in multiple.items() if any((key, event.when) in left for event in events)}
    if far or multiple:
        stats["paired"] += len(far) + len(multiple)
        doubt, mixed = _pairs(far, multiple, lines, model)
        for row in rows:
            why = ("이름과 날짜의 짝을 확인해 주세요"
                   if row["key"] in mixed or (row["key"], row["evidence"]["when"]) in doubt else None)
            if why and row["status"] == "pending":
                row.update(status="unread", evidence=dict(row["evidence"], reason=why))
            if row["key"] in multiple and row["key"] not in mixed:
                row["key"] = (row["key"], row["date"], row["end_date"])
    return [*rows, *lost]


def _joined_parts(done, rows, title, until, stats, model):
    """앞 묶음에서 읽은 일을 뒤 묶음이 다시 적었으면 한 줄로 둔다. 날은 달력이, 같은 일인지는 AI가 본다. 답이 없으면 둘 다 둔다."""
    days = {row["date"] for row in done if row["status"] == "pending"} & {row["date"] for row in rows if row["status"] == "pending"}
    olds, news = ({n: row for n, row in enumerate(group, first) if row["date"] in days and row["status"] == "pending"}
                  for group, first in ((done, 1), (rows, len(done) + 1)))
    if not days or monotonic() > until:
        return [*done, *rows]
    shown = [[dict(id=n, name=row["title"], date=str(row["date"]), end=row["end_date"] and str(row["end_date"]), weekdays=[],
                   kind="쉬는 날" if row["closed"] else {"event": "행사", "period": "기간·마감"}[row["kind"]], document=title, rooms=[],
                   quote=row["evidence"]["quote"]) for n, row in group.items()] for group in (news, olds)]
    before = monotonic()
    try:
        pairs = event_match.match(dict(new=shown[0], old=shown[1]), model=model)
    except (ModelError, TimeoutError):
        pairs = set()
    stats["seconds"].append(round(monotonic() - before, 3))
    gone = set()
    for n, o in sorted(pairs):
        new, old = news.get(n), olds.get(o)
        # 날이나 쉬는 날 여부가 다르면 어느 쪽도 버리지 않는다. 하루만 적은 줄은 같은 날 시작하는 기간에 담긴다
        if not new or not old or new["date"] != old["date"] or new["closed"] != old["closed"] or o in gone:
            continue
        if new["end_date"] in (None, old["end_date"]):
            # 뒤 묶음이 반 이름까지 적었으면(소나무반 숲 놀이 ⊃ 숲 놀이) 더 자세한 줄을 남긴다
            short, full = ("".join(row["title"].split()) for row in (old, new))
            gone.add(o if new["end_date"] == old["end_date"] and short != full and short in full else n)
        elif old["end_date"] is None:
            gone.add(o)
    return [row for n, row in enumerate([*done, *rows], 1) if n not in gone]


def extract(title, start, chunks, names=(), *, rooms=(), model=None, stats=None, end=None, images=()):
    """자료 한 판의 일정 줄들. status가 unread인 줄은 사람이 확인할 때까지 어디서도 쓰지 않는다."""
    data, positions, left = source(title, start, chunks, names)
    stats = {} if stats is None else stats
    stats.update(seconds=[], reasked=0, paired=0)
    head, *lines = data["lines"]
    parts = list(_parts(head, lines, start)) if lines else []
    if len(parts) > MAX_PARTS:  # 제목마다 끊어 묶음이 늘었으면 가득 채워 나눈다
        parts = list(_parts(head, lines, start, at_headings=False))
    if len(parts) > MAX_PARTS:
        raise ValueError("자료가 너무 길어요")
    months = {start.month, (start + timedelta(days=31)).month, *(int(m[1]) for _, line in data["lines"] for m in MONTH.finditer(line)),
              *(int(m[2]) for _, line in data["lines"] for m in DATE.finditer(line) if m[2])}
    rows, until = [], monotonic() + 150
    for number, part in enumerate(parts):
        found = [dict(row, key=None if row["key"] is None else (number, row["key"]))
                 for row in _read(part, start, positions, months, rooms, model, until, stats, end)]
        rows = _joined_parts(rows, found, data["lines"][0][1], until, stats, model)
    # AI에 보내지 않은 문단의 날짜는 사람이 원문을 보고 정한다
    hidden = {}
    for group in left:
        for token in dict.fromkeys(group["dates"]):
            if _possible(token, start):
                n = max(positions) + 1 + len(hidden)
                hidden[n] = _left((n, token), {n: "읽지 않은 문단"}, {n: dict(chunk=group["chunk"], line=group["line"])}, start)
    rows = _merged([*rows, *hidden.values()])
    if images:
        stats["paired"] += _confirm(rows, images, model)
    return rows


def _confirm(rows, images, model):
    candidates = [(i, row) for i, row in enumerate(rows) if row["status"] == "pending"]
    def when(day):
        return f"{day.year}년 {day.month}월 {day.day}일({WEEK[day.weekday()]})"
    words, questions = event_confirm.QUESTIONS, []
    for i, row in candidates:
        repeated = len({r["date"] for r in rows if r["title"] == row["title"]}) > 1
        question = words["day"].format(name=row["title"], date=when(row["date"]), alternative=words["alternative"] if repeated else "")
        summary = f"- {row['title']}: {when(row['date'])}" + (f" ~ {when(row['end_date'])}" if row["end_date"] else "")
        questions.append(dict(id=i, summary=summary, question=question + (words["end"].format(date=when(row["end_date"])) if row["end_date"] else "")))
        if row["closed"]:
            questions.append(dict(id=len(rows)+i, closed=True, question=words["closed"].format(name=row["title"], date=when(row["date"]))))
    answers = event_confirm.confirm(images, questions, model=model)
    for i, row in candidates:
        check, closed = answers.get(i, {}), answers.get(len(rows)+i, {})
        row["evidence"].update(check_score=check.get("score"), closed_score=closed.get("score"), all_score=check.get("all_score"))
        if not check.get("passed") or row["closed"] and not closed.get("passed"):
            row.update(status="unread", evidence=dict(row["evidence"], reason="이름과 날짜의 짝을 확인해 주세요"))
    return len(candidates)


def has_written_date(text, day, reference):
    """원문에 해당 날짜가 있고, 적힌 요일도 달력과 맞는지 본다. reference는 생략한 연도의 기준일이다."""
    return any(_on(m[0], day, reference, {day.month})
               and (not (weekday := _weekday(text, m[0], m[0])) or weekday == WEEK[day.weekday()])
               for m in TOKEN.finditer(text))
