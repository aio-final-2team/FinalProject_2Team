"""자료 맞춰 보기의 입력을 만들고 답을 원문과 대조한다. 두 줄이 같은 일인지는 스케줄 담당이 정한다."""

import re
from datetime import date
from time import monotonic

from agents import doc_compare
from agents.llm import ModelError
from app.modules.documents.menu_check import DATE, _day_of, source

# 한 번에 보내는 양. 길면 중간의 줄을 건너뛰기 쉬워서 재어 본 길이(약 2만 자)까지만 보낸다.
MAX_CHARS, MAX_CALLS, NEW_CHARS = 24_000, 6, 12_000
QUOTE = 300
WEEKDAY = re.compile(r"\([월화수목금토일](?:요일)?\)|[월화수목금토일]요일")


def _day(match, start):
    """연도까지 적은 날은 그대로, 없으면 시행일에 맞춘다. 달력에 없는 날은 원문 글자로 둔다."""
    year, month, number, _ = match.groups()
    try:
        return str(date(int(year), int(month), int(number)) if year else _day_of(match[0].strip(), start) or match[0].strip())
    except ValueError:
        return match[0].strip()


def value_key(value, start):
    """같은 날을 다르게 적은 값끼리 같아지는 글. 날짜는 달력으로 바꾸고 나머지 글자는 그대로 견준다."""
    days = [_day(match, start) for match in DATE.finditer(value)]
    rest = WEEKDAY.sub(" ", DATE.sub(" ", value)) if days else value  # 요일만 적은 값은 요일이 곧 값이다
    return "|".join([*days, re.sub(r"\W+", "", rest)])


def _slices(doc, limit):
    """긴 자료는 줄에서 나눈다. 나눈 조각마다 제목 줄을 다시 붙인다."""
    title, *lines = doc["lines"]
    part, size = [title], len(title[1])
    for pair in lines:
        if len(pair[1]) > limit:
            raise ValueError("한 줄이 너무 길어요")
        if size + len(pair[1]) > limit and len(part) > 1:
            yield dict(doc, lines=part)
            part, size = [title], len(title[1])
        part.append(pair)
        size += len(pair[1])
    yield dict(doc, lines=part)


def _size(doc):
    return sum(len(line) for _, line in doc["lines"])


def prepare(new, others, names=()):
    """(AI에 보낼 묶음들, 줄 번호 → 원문 자리, 못 넣은 자료 수). 가까운 자료부터 받아 상한까지 담는다."""
    index, readable = {}, []
    for doc in (new, *others):
        data, positions, _ = source(doc["title"], doc["start"], doc["chunks"], names)
        first, lines, bodies = len(index), [], {n: body.splitlines() for n, body in doc["chunks"]}
        for n, line in data["lines"]:
            lines.append([first + n, line])
            at = positions[n]  # AI에는 이름과 연락처를 가린 줄(text)을 보내고, 사람과 답에는 원문 줄(raw)을 쓴다
            index[first + n] = dict(at, document_id=doc["id"], text=line, start=doc["start"],
                                    raw=line if at["chunk"] < 0 else bodies[at["chunk"]][at["line"] - 1])
        readable.append({"title": lines[0][1], "from": str(doc["start"]), "to": doc["end"] and str(doc["end"]),
                         "rooms": doc["rooms"], "lines": lines})
    parts = list(_slices(readable[0], NEW_CHARS))
    if len(parts) > MAX_CALLS:
        raise ValueError("자료가 너무 길어요")
    room = MAX_CHARS - max(map(_size, parts))
    batches, skipped = [[]], 0
    for doc in readable[1:]:
        for piece in _slices(doc, room):
            if batches[-1] and sum(map(_size, batches[-1])) + _size(piece) > room:
                if (len(batches) + 1) * len(parts) > MAX_CALLS:
                    skipped += 1
                    break
                batches.append([])
            batches[-1].append(piece)
    payloads = [{"new": part, "others": batch} for part in parts for batch in batches if batch]
    return payloads, index, skipped


def _allowed(payload):
    """쪽마다 이번에 보낸 줄 번호."""
    return {side: {n for doc in documents for n, _ in doc["lines"]}
            for side, documents in (("new", [payload["new"]]), ("old", payload["others"]))}


def _entries(cells, allowed, index, whole):
    """줄 번호가 받은 목록에 있고 값이 그 줄에 그대로 있는 것만 남긴다. whole이면 값을 잘못 옮긴 줄은 줄째로 남긴다."""
    entries = []
    for cell in cells:
        if cell.line not in allowed:
            continue
        at, value = index[cell.line], cell.value
        if value not in at["text"] and not whole:
            continue
        if value not in at["raw"]:
            value = at["raw"][:QUOTE]
        key = value_key(value, at["start"])
        entry = dict(document_id=str(at["document_id"]), chunk=at["chunk"], line=at["line"], value=value,
                     quote=at["raw"] if len(at["raw"]) <= QUOTE else value, key=key, days=key.split("|")[:-1])
        if entry not in entries:
            entries.append(entry)
    return entries


def check(difference, allowed, index):
    """원문과 맞는 엇갈림 하나. 값을 잘못 옮겼으면 그 줄을 통째로 보여 준다.
    두 쪽이 같은 값을 다르게 적었을 뿐이면 None이고, 어느 줄인지 못 찾으면 LookupError다."""
    for whole in (False, True):
        sides = {side: _entries(getattr(difference, side), allowed[side], index, whole) for side in ("new", "old")}
        same = {e["key"] for e in sides["new"]} & {e["key"] for e in sides["old"]}
        left = {side: [e for e in entries if e["key"] not in same] for side, entries in sides.items()}
        if all(left.values()):
            return dict(what=difference.what, closed=difference.closed, **left)
    if not all(sides.values()):
        raise LookupError("엇갈린 줄을 못 찾음")
    return None


def _misquoted(differences, allowed, index):
    """받지 않은 줄을 가리키거나 그 줄에 없는 값. AI에 돌려주고 다시 옮기게 한다."""
    for difference in differences:
        for side in ("new", "old"):
            for cell in getattr(difference, side):
                if cell.line not in allowed[side] or cell.value not in index[cell.line]["text"]:
                    yield [f"{difference.what} · {side}", f"{side}의 {cell.line}번 줄에 이 값이 그대로 없다", cell.value]


def _covered(difference, others, allowed):
    """다시 받은 답에 같은 줄들을 맞댄 엇갈림이 있나. 받지 않은 줄 번호는 고쳤을 테니 견주지 않는다."""
    lines = {side: {c.line for c in getattr(difference, side)} & allowed[side] for side in ("new", "old")}
    return any(all(not mine or mine & {c.line for c in getattr(other, side)} for side, mine in lines.items())
               for other in others)


def _answer(payload, index, model, stats, until):
    """어긋난 칸은 알려 주고 한 번만 더 묻는다. 그래도 어긋난 엇갈림은 줄째로 보여 주거나 못 맞춰 본 곳(lost)으로 센다."""
    allowed = _allowed(payload)

    def ask(problems=()):
        before = monotonic()
        if before > until:
            raise TimeoutError("자료 맞춰 보기 시간 초과")
        try:
            differences, broken = doc_compare.compare(payload, model=model, problems=problems)
        finally:
            stats["seconds"].append(round(monotonic() - before, 3))
        return differences, broken, [*broken, *_misquoted(differences, allowed, index)][:20]

    differences, broken, problems = ask()
    if problems:
        stats["reasked"] += 1
        try:
            again, broken, _ = ask(problems)
            # 고치면서 지운 엇갈림은 첫 답에서 되살린다
            differences = [*again, *(d for d in differences if not _covered(d, again, allowed))]
        except (ModelError, TimeoutError):
            pass  # 첫 답을 쓴다
    stats["lost"] += len(broken)
    found = []
    for difference in differences:
        try:
            if item := check(difference, allowed, index):
                found.append(item)
        except LookupError:
            stats["lost"] += 1
    return found


def extract(new, others, names=(), *, model=None, stats=None, until=None):
    """새 자료 하나를 쓰고 있는 자료들과 맞춰 본다. 엇갈린 곳 목록과 못 본 자료 수를 돌려준다.
    stats의 lost는 엇갈렸다는데 어디인지 끝내 못 찾은 수다. 부르는 쪽이 사람에게 알린다."""
    payloads, index, skipped = prepare(new, others, names)
    stats = {} if stats is None else stats
    stats.update(calls=len(payloads), skipped=skipped, lost=0, seconds=[], reasked=0)
    # 배정을 쥔 5분 안에 끝낸다. 부르기 하나는 끊겨서 다시 하는 것까지 길어야 138초다.
    until = until or monotonic() + 150
    return [item for payload in payloads for item in _answer(payload, index, model, stats, until)], skipped
