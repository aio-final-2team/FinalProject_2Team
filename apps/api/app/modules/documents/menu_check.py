"""식단의 원문 인용·달력·형식을 대조한다. 어떤 자료가 식단인지는 스케줄 담당이 정한다."""

import re
from collections import defaultdict
from datetime import date, timedelta
from time import monotonic

from pydantic import ValidationError

from agents import menu_book
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import ModelError
from app.core.memory_rules import mask_child_names
from app.core.schedule import school_day

# 날짜처럼 적힌 원문 위치는 빠짐 검사에만 쓴다. 이 목록에서 식사를 만들지 않는다.
# 뒤에 '주'가 오면 뺀다. '12월 3주'의 3은 날이 아니라 몇째 주여서, 두면 12월 3일을 빠뜨린 것으로 센다.
DATE = re.compile(r"(?<![\d.])(?:(?:(\d{4})\s*[-./년]\s*)?(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?|(\d{1,2})일)(?!\d|\s*주)")
# 식단표의 날짜 칸은 '8(월)'·'2. 8.(월)'·'월<br>(8)'처럼 원마다 다르게 적는다. '8일(월)' 한 꼴로 맞춘 뒤 읽고 대조한다.
_DOW, _GAP = r"([월화수목금토일])(?:요일)?", r"(?:\s|<br>)*"
DAY_FIRST = re.compile(rf"(?:(\d{{4}})\s*[.년]\s*)?(?:(\d{{1,2}})\s*[./월]\s*)?(\d{{1,2}})\s*[.일]?{_GAP}(?:\(\s*|(?<=>)){_DOW}\s*\)?")
DOW_FIRST = re.compile(rf"{_DOW}{_GAP}\(?\s*(?:(\d{{1,2}})\s*[./월]\s*)?(\d{{1,2}})\s*[.일]?\s*\)?")
BARE_DAY = re.compile(r"(?<![^\s~(])(\d{1,2})(?=\s*\(\s*[월화수목금토일](?:요일)?\s*\))")
# 표에서 날짜가 나란히 적힌 줄의 칸. '5.6' 같은 알레르기 번호 칸은 날짜로 보지 않는다.
DAY_CELL = re.compile(r"\s*(?:\d{4}\s*[-./년]\s*)?(?:(?:\d{1,2}\s*[-./월]\s*)?\d{1,2}일(?!\s*주).*|\d{1,2}/\d{1,2}\s*(?:\([월화수목금토일]\))?\s*)")
MARKS = re.compile(r"[①-⑳]|\d{1,2}")
# '돈육(오징어⑰)볶음⑤⑥', '(김치⑨)콩나물국⑤', '김치(9)볶음밥(5.6)'처럼 이름 가운데 적힌 번호
INNER = re.compile(r"[①-⑳]|(?<=\()\s*\d{1,2}(?:\s*[.,·]\s*\d{1,2})*\s*\.?\s*(?=\))")
WEEK = "월화수목금토일"
# 자료에 적힌 달. '5.6' 같은 알레르기 번호와 섞이지 않게 '1월'과 '1/18' 꼴만 본다.
MONTH = re.compile(r"(?<![\d.])(\d{1,2})\s*(?:월|/\s*\d)")


def numbers(marks):
    if not re.fullmatch(r"[①-⑳\d.,()·\s]*", marks):
        raise ValueError("번호 모양")
    result = [int(m) if m.isascii() else ord(m) - 0x245F for m in MARKS.findall(marks)]
    if any(not 1 <= n <= 99 for n in result) or (marks and not result):
        raise ValueError("번호 범위")
    return result


def _paragraphs(body):
    """빈 줄로 나눈 문단마다 (줄 번호, 원문)."""
    group = []
    for offset, raw in enumerate(body.splitlines(), 1):
        if raw.strip():
            group.append((offset, raw))
        elif group:
            yield group
            group = []
    if group:
        yield group


def _words(groups):
    return "\n".join(raw for group in groups for _, raw in group)


def _day_cell(cell):
    """요일이 함께 적힌 날짜 칸을 '2월 8일(월)' 꼴로 맞춘다. 날짜 칸이 아니면 그대로 둔다."""
    text = cell.strip()
    if match := DAY_FIRST.fullmatch(text):
        year, month, day, dow = match.groups()
    elif match := DOW_FIRST.fullmatch(text):
        year, (dow, month, day) = None, match.groups()
    else:
        return BARE_DAY.sub(r"\1일", cell)  # '31(수)_국없는날'처럼 뒤에 말이 붙은 칸
    return f" {year + '년 ' if year and month else ''}{month + '월 ' if month else ''}{day}일({dow}) "


def _same_dates(body):
    """표의 날짜 칸과 줄글의 '8(월)'을 한 꼴로 맞춘다. 줄 수와 칸 수는 바뀌지 않는다."""
    lines = body.splitlines()
    for n, line in enumerate(lines):
        if "|" not in line:
            lines[n] = BARE_DAY.sub(r"\1일", line)
            continue
        cells = line.split("|")
        # 숫자만 적힌 줄은 바로 아래 줄에 요일이 나란히 있을 때만 날짜로 본다. 열량·번호 줄은 그대로 둔다.
        below = next((row.split("|") for row in lines[n + 1:n + 3] if re.search("[월화수목금토일]", row)), [])
        paired = [i for i, cell in enumerate(cells) if re.fullmatch(r"\d{1,2}", cell.strip()) and i < len(below)
                  and re.fullmatch(_DOW, below[i].strip())]
        lines[n] = "|".join(f" {cell.strip()}일 " if len(paired) > 1 and i in paired else _day_cell(cell)
                            for i, cell in enumerate(cells))
    return "\n".join(lines)


def _dated(line):
    """날짜가 나란히 적힌 표의 줄인지. 한 달 식단표는 주마다 이런 줄이 다시 나온다."""
    return "|" in line and sum(bool(DAY_CELL.fullmatch(cell)) for cell in line.split("|")) > 1


def _week_row(row, lines):
    """이 칸 바로 위 날짜 줄에 적힌 날짜들. 날짜 줄이 없거나 한 칸에 여러 날을 적은 표면 비어 있다."""
    n = row.line
    while (line := lines.get(n)) and line.strip().startswith("|"):
        if _dated(line):
            cells = [[m[0].strip() for m in DATE.finditer(cell)] for cell in line.split("|") if DAY_CELL.fullmatch(cell)]
            return [token for token, in cells] if all(len(found) == 1 for found in cells) else []
        n -= 1
    return []


def _other_week(row, lines):
    """바로 위 날짜 줄에 없는 날짜로 옮긴 답인지. 다른 주의 날짜 줄에서 빌려 온 날짜는 받지 않는다."""
    if not DATE.search(row.when):  # 날짜 줄이 없는 표의 요일은 기간과 함께 대조한다. 있는데 요일만 남았으면 어느 주인지 모른다
        return bool(_week_row(row, lines))
    n = row.line
    while (line := lines.get(n)) and line.strip().startswith("|"):
        if _dated(line):
            return not re.search(rf"(?<!\d){re.escape(row.when)}", line)
        n -= 1
    return False


def months(lines):
    return {int(m) for line in lines for m in MONTH.findall(line) if 1 <= int(m) <= 12}


def _own_day(row, lines, start):
    """요일만 옮긴 답을 바로 위 날짜 줄의 그 요일 하루로 맞춘다. 그대로 두면 한 주의 음식이 다른 주의 같은 요일에도 붙는다."""
    when = row.when.removesuffix("요일")
    if len(when) != 1 or when not in WEEK or not (tokens := _week_row(row, lines)):
        return row
    own = [(token, day) for token in tokens for day in _days_of(token, start, months(lines.values()))
           if day.weekday() == WEEK.index(when)]
    return row.model_copy(update=dict(when=own[0][0], day=own[0][1])) if len(own) == 1 else row


def source(title, start, chunks, names=(), *, person=False, menu=False):
    """AI에 보낼 줄과 원문 위치, 보내지 않은 문단. 지시처럼 적힌 문단만 빼고 나머지는 읽는다.
    person은 사람이 채운 칸을 원문과 맞출 때다. AI에 보내지 않아서 빼지 않는다.
    menu는 식단표다. 날짜 칸을 한 꼴로 맞춰 적어 AI의 답과 원문 대조가 같은 날짜 글자를 쓴다."""
    if menu:
        chunks = [(index, _same_dates(body)) for index, body in chunks]
    lines, positions, left = [], {}, []
    for index, body in [(-1, title), *chunks]:
        groups = list(_paragraphs(body))
        kept = [g for g in groups if person or not suspicious_chunk(_words([g]))]
        if not person and suspicious_chunk(_words(kept)):  # 문단을 넘어 이어지면 조각 전체를 뺀다
            kept = []
        left += [dict(chunk=index, line=g[0][0], dates=[m[0].strip() for m in DATE.finditer(_words([g]))])
                 for g in groups if g not in kept]
        if index == -1 and not kept:
            kept = [[(1, "자료")]]
        for offset, raw in (line for group in kept for line in group):
            n = len(lines)
            lines.append([n, mask_sensitive(mask_child_names(raw, names))])
            positions[n] = dict(chunk=index, line=offset)
    refs = []
    for n, line in lines:
        for match in DATE.finditer(line):
            refs.append([len(refs), n, match[0].strip()])
    return dict(effective_from=start.isoformat(), lines=lines, date_refs=refs), positions, left


def _matches_day(token, day, start, written=()):
    """'18일'처럼 달이 없는 날짜는 시행일의 달이거나, 자료에 적힌 달(written)이면 시행일부터 두 달 안의 날이다.
    다음 달 식단표는 흔히 이달 말에 올린다."""
    match = DATE.fullmatch(token)
    if not match:
        return False
    year, month, number, only = match.groups()
    if only:
        return int(only) == day.day and ((day.year, day.month) == (start.year, start.month)
                                         or (day.month in written and 0 <= (day - start).days <= 62))
    return ((int(month), int(number)) == (day.month, day.day)
            and (int(year) == day.year if year else abs((day - start).days) < 366))


def _days_of(token, start, written=()):
    return [day for i in range(-31, 366) if _matches_day(token, day := start + timedelta(days=i), start, written)]


def _day_of(token, start, written=()):
    """원문 날짜 글자가 가리키는 날. 연도가 없으면 시행일 한 달 전부터 처음 맞는 날이고, '18일'만 있으면 자료에 적힌 달 가운데 늦은 쪽이다."""
    found = _days_of(token, start, written)
    return found[-1 if DATE.fullmatch(token)[4] else 0] if found else None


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


# '상추/쌈장 (5.6)'처럼 빗금으로 이은 뒤 한 칸 띄운 번호는 묶음 전체의 것이다. '쌀밥/김치⑨'처럼 바로 붙은 번호는 아니다.
# '쌀밥/미역국 불고기 (5.6)'의 번호는 불고기의 것이라, 빗금 뒤에서는 띄어 쓴 말까지 묶지 않는다.
SHARED = re.compile(r"[^\s|,/()①-⑳\d][^|,/()①-⑳]*(?:/[^\s|,/()①-⑳]+)+(?=[ \t]+\(\s*\d)")


def _splits(line, start, end):
    """번호를 같이 쓰는 묶음에서 빗금 한쪽만 떼어 낸 자리인지."""
    return any(g.start() < start and end <= g.end() and line[start - 1] == "/"
               or g.start() <= start and end < g.end() and line[end] == "/" for g in SHARED.finditer(line))


def _misshapen(name):
    """음식 하나의 이름으로 볼 수 없는 꼴. 짝이 안 맞거나 통째로 감싼 괄호, 괄호 밖의 쉼표다."""
    return (any(name.count(a) != name.count(b) for a, b in ("[]", "()", "【】"))
            or "," in re.sub(r"[\[(【].*?[\])】]", "", name)
            or re.fullmatch(r"\[[^\[\]]*\]|\([^()]*\)|【[^【】]*】", name) is not None)


def dish(name, marks, line, *, when="", label="", lines=(), person=False):
    """person은 사람이 적은 칸이다. 원문에 있는 글자면 나누는 방식은 사람을 따른다."""
    if "○○" in name or not any(c.isalpha() for c in name) or "|" in name or "\n" in name:
        raise ValueError("음식 이름이 아니다")
    if not person and _misshapen(name):
        raise ValueError("음식마다 이름만 하나씩 적는다. 감싼 괄호와 쉼표는 이름이 아니다")
    # 번호가 바로 이 음식에 붙어 있는지 확인한다. 다른 칸의 번호를 빌려올 수 없다.
    # 표시를 덜 옮겼으면 막는다. '스파게티, ②⑤'에서 ②⑤를 빼고 이름만 적은 것도 걸린다.
    pattern = re.escape(name) + r"[ \t,]*" + re.escape(marks) + r"(?!\d|[ \t,]*[①-⑳]|\s*\(\d)"
    spots = [m.start() for m in re.finditer(pattern, line)
             if _aligned(line, m.start(), lines, when) and _aligned(line, m.start(), lines, label)]
    if not spots:
        raise ValueError("그 날짜·끼니 칸에 이 이름과 표시가 그대로 없다")
    if not person and all(_splits(line, at, at + len(name)) for at in spots):
        raise ValueError("빗금으로 이은 음식 전체에 붙은 번호다. 빗금까지 넣어 이름 하나로 적는다")
    # 이름 가운데 번호도 이 음식의 재료다. 빼면 그 재료로 묻거나 아이 알레르기와 맞춰 볼 때 놓친다.
    inner = [n for m in INNER.findall(name) for n in numbers(m)]
    return dict(name=name, marks=marks, numbers=list(dict.fromkeys(inner + numbers(marks))))


def _misquoted(reading, lines):
    """원문에 그 글자 그대로 없는 음식 칸. AI에 돌려주고 다시 옮기게 한다."""
    for i, row in enumerate(reading.rows):
        if row.foods and _other_week(row, lines):
            yield [f"rows.{i}.when", f"{row.line}번 줄 · 바로 위 날짜 줄에 이 날짜가 없다", row.when]
            continue
        for j, (name, marks) in enumerate(row.foods):
            try:
                dish(name, marks, lines.get(row.line, ""), when=row.when, label=row.label, lines=lines.values())
            except ValueError as error:
                yield [f"rows.{i}.foods.{j}", f"{row.line}번 줄 · {error}", name + marks]


def _carried(reading):
    """옮긴 음식 수. 빗금으로 이은 이름은 이은 만큼 세고, 글자 없이 번호만 적은 칸은 음식으로 세지 않는다."""
    return sum(name.count("/") + 1 for row in reading.rows for name, _ in row.foods if any(c.isalpha() for c in name))


def _foods(row, line, lines):
    try:
        return [dish(name, marks, line, when=row.when, label=row.label, lines=lines)
                for name, marks in row.foods]
    except ValueError:
        return []


def legend_matches(number, name, line):
    # 풀이가 다른 번호의 옆에 있으면 같은 줄이어도 받지 않는다.
    for mark in MARKS.finditer(line):
        if (int(mark[0]) if mark[0].isascii() else ord(mark[0]) - 0x245F) == number:
            before, after = line[:mark.start()], line[mark.end():]
            if (after.lstrip(" |:.=-·)").startswith(name) or
                    ("|" in line and before.rstrip(" |:.=-·(").endswith(name))):
                return True
    return False


def marker(status, reason="", legend=None, **evidence):
    return dict(day=None, meal="", dishes=[], legend=legend or {}, status=status, evidence=dict(reason=reason, **evidence))


def check(data, positions, reading, closed=(), left=()):
    """left는 AI에 보내지 않은 문단이다. 그 안의 식단은 사람이 원문을 보고 채운다."""
    lines = dict(data["lines"])
    start = date.fromisoformat(data["effective_from"])
    if not left and not reading.rows and not reading.legend and not {"menu", "legend"}.intersection(reading.kinds):
        return [marker("empty")]
    legend, sources, issues = {}, [], ["읽지 않은 문단 확인"] if left else []
    failures = {"other"} if left else set()
    for number, name, n in reading.legend:
        line = lines.get(n, "")
        if (name not in line or "○○" in name or not legend_matches(number, name, line)
                or legend.get(str(number), name) != name):
            legend[str(number)] = None
            issues.append(f"{number}번 풀이 확인")
            failures.add("legend")
            continue
        legend[str(number)] = name
        sources.append(positions[n])
    results, covered, written = {}, set(), months(lines.values())
    periods = []
    for period in reading.periods:
        first, last = period.first, period.last
        if abs((first - start).days) > 366 or not 0 <= (last - first).days <= 62:
            issues.append("적용일·기간 확인")
            failures.add("other")
            continue
        periods.append((list(days(first, last, closed)), period.meals))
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
            dates = [r.day] if _matches_day(r.when, r.day, start, written) else []
        if abs((r.day - start).days) > 366:
            issues.append("제공일 확인")
            failures.add("other")
            continue
        dishes = _foods(r, line, lines.values()) if dates and line and r.line != 0 and not _other_week(r, lines) else []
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
    if not legend and (left or "legend" in reading.kinds):
        for item in results.values():  # 풀이를 못 읽은 자료는 번호가 없는 것을 근거로 쓰지 않는다
            item["evidence"]["legend_unread"] = True
    # (5.6.13)처럼 날짜 꼴인 알레르기 번호는 그 음식에 옮겨 적었으면 다룬 글자다.
    marks = defaultdict(str)
    for r in reading.rows:
        for name, mark in r.foods:
            marks[r.line] += mark + " "
    unused = [dict(positions[n], token=t) for i, n, t in data["date_refs"] if i not in reading.other_dates
              and t not in marks[n] and not any(_matches_day(t, d, start, written) for d in covered)]
    unused += [dict(chunk=g["chunk"], line=g["line"], token=t) for g in left for t in dict.fromkeys(g["dates"])]
    rows = list(results.values())
    failures.update(kind for kind, failed in (("date", bool(unused)), ("meal", "menu" in reading.kinds and not rows),
                                               ("legend", "legend" in reading.kinds and not legend)) if failed)
    if unused or ("menu" in reading.kinds and not rows) or ("legend" in reading.kinds and not legend):
        issues.append("원문 날짜·끼니·풀이 확인")
    if issues:
        # 원장 할 일은 남은 날짜와 읽은 식단이 모두 지나면 내린다.
        ahead = covered.union(filter(None, (_day_of(u["token"], start, written) for u in unused)))
        rows.append(marker("unread", ", ".join(dict.fromkeys(issues)), legend, unused=unused, sources=sources, failures=sorted(failures),
                           standalone=not rows, **({"until": max(ahead).isoformat()} if ahead else {})))
    elif legend:
        rows.append(marker("pending", legend=legend, sources=sources, standalone=not rows))
    return rows or [marker("unread", "식단 확인", failures=["other"])]


# 한 번에 읽는 양. 길게 보내면 수백 줄 안내에 섞인 한 끼를 건너뛴다.
MAX_LINES, MAX_CHARS, MAX_LINE = 300, 12000, 48000


def batches(data):
    """조각 번호와 원문 줄 번호를 유지한다. 긴 표는 머리와 구분선을 다음 묶음에도 보낸다.
    주마다 날짜 줄이 다시 나오는 표는 가장 가까운 날짜 줄을 보낸다. 첫 주 줄을 보내면 셋째 주 음식이 첫 주 날짜로 읽힌다."""
    lines = data["lines"]
    if not lines:
        raise ValueError("본문 없음")
    title = lines[:1] if lines[0][0] == 0 else []
    batch, header, cells, length = title.copy(), [], 0, 0
    for pair in lines[len(title):]:
        _, line = pair
        if len(line) > MAX_LINE:
            raise ValueError("한 줄이 너무 길어요")
        tabular = line.strip().startswith("|")
        if not tabular:
            header, cells = [], 0
        if tabular and cells < 2:
            header.append(pair)
        elif tabular and _dated(line):
            header = [p for p in header if not _dated(p[1])] + [pair]
        if len(batch) > len(title) and (len(batch) >= MAX_LINES or length + len(line) > MAX_CHARS
                                        or (tabular and cells >= 12)):
            yield _part(data, batch)
            batch = title + [p for p in header if p != pair]
            cells, length = len(header), sum(len(s) for _, s in batch)
        batch.append(pair)
        length += len(line)
        cells += int(tabular)
    if len(batch) > len(title):
        yield _part(data, batch)


def _part(data, lines):
    indices = {i for i, _ in lines}
    return dict(data, lines=lines, date_refs=[ref for ref in data["date_refs"] if ref[1] in indices])


def _reading(part, lines, model, stats, until):
    """칸 하나 때문에 자료 한 판이나 한 끼를 버리지 않는다. 어긋난 칸을 알려 주고 한 번만 더 묻는다."""
    start = date.fromisoformat(part["effective_from"])

    def ask(problems=()):
        before = monotonic()
        if before > until:
            raise TimeoutError("식단 읽기 시간 초과")
        try:
            reading = menu_book.read(part, model=model, problems=problems)
            return reading.model_copy(update=dict(rows=[_own_day(row, lines, start) for row in reading.rows]))
        finally:
            stats["seconds"].append(round(monotonic() - before, 3))

    try:
        first = ask()
        wrong = list(_misquoted(first, lines))[:20]
    except (ValidationError, ModelError) as error:
        first, wrong = None, menu_book.misshapen(error)
        if not wrong:
            raise
    if not wrong:
        return first
    stats["reasked"] += 1
    try:
        again = ask(wrong)
    except (ValidationError, ModelError, TimeoutError):
        if first is None:
            raise
        return first  # 읽은 끼니는 살리고 어긋난 끼니만 사람이 확인한다
    # 어긋난 음식을 고치지 않고 지운 답은 쓰지 않는다. 빠진 음식은 원문 대조로 알아챌 수 없다.
    return again if first is None or _carried(again) >= _carried(first) else first


def extract(title, start, chunks, closed=(), names=(), *, model=None, stats=None):
    data, positions, left = source(title, start, chunks, names, menu=True)
    parts = list(batches(data))
    if len(parts) > 32 or not (parts or left):  # 문단이 모두 빠졌으면 그 날짜라도 사람에게 남긴다
        raise ValueError("자료 확인 필요")
    stats = {} if stats is None else stats
    stats.update(chars=sum(len(v) for _, v in data["lines"]), lines=len(data["lines"]),
                 parts=len(parts), skipped=len(left), seconds=[], reasked=0)
    # 배정을 쥔 5분 안에 끝낸다. 부르기 하나는 끊겨서 다시 하는 것까지 길어야 138초다.
    until = monotonic() + 160
    lines = dict(data["lines"])
    readings = [_reading(part, lines, model, stats, until) for part in parts]
    # 날짜 누락·반복 기간과 아래쪽 번호 풀이는 모든 조각을 읽은 뒤 한 번만 대조한다.
    combined = menu_book.Reading.model_construct(
        **{field: [value for reading in readings for value in getattr(reading, field)]
           for field in menu_book.Reading.model_fields})
    return check(data, positions, combined, closed, left)
