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
        first, lines = len(index), []
        for n, line in data["lines"]:
            lines.append([first + n, line])
            index[first + n] = dict(positions[n], document_id=doc["id"], text=line, start=doc["start"])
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


def _entries(cells, allowed, index):
    """줄 번호가 받은 목록에 있고 값이 그 줄에 그대로 있는 것만 남긴다."""
    entries = []
    for cell in cells:
        n, value = cell.line, cell.value
        if n not in allowed or value not in index[n]["text"]:
            continue
        at = index[n]
        key = value_key(value, at["start"])
        entry = dict(document_id=str(at["document_id"]), chunk=at["chunk"], line=at["line"], value=value,
                     quote=at["text"] if len(at["text"]) <= QUOTE else value, key=key, days=key.split("|")[:-1])
        if entry not in entries:
            entries.append(entry)
    return entries


def check(difference, payload, index):
    """원문과 맞는 엇갈림 하나. 값이 원문에 없거나 두 쪽이 같은 값이면 None이다."""
    new = _entries(difference.new, {n for n, _ in payload["new"]["lines"]}, index)
    old = _entries(difference.old, {n for doc in payload["others"] for n, _ in doc["lines"]}, index)
    same = {e["key"] for e in new} & {e["key"] for e in old}
    new, old = ([e for e in side if e["key"] not in same] for side in (new, old))
    if not new or not old:
        return None
    return dict(what=difference.what, closed=difference.closed, new=new, old=old)


def _misquoted(differences, payload, index):
    """받지 않은 줄을 가리키거나 그 줄에 없는 값. AI에 돌려주고 다시 옮기게 한다."""
    for difference in differences:
        for side, documents in (("new", [payload["new"]]), ("old", payload["others"])):
            allowed = {n for doc in documents for n, _ in doc["lines"]}
            for cell in getattr(difference, side):
                if cell.line not in allowed or cell.value not in index[cell.line]["text"]:
                    yield [f"{difference.what} · {side}", f"{side}의 {cell.line}번 줄에 이 값이 그대로 없다", cell.value]


def _answer(payload, index, model, stats, until):
    """줄 하나를 잘못 옮겼다고 자료를 통째로 버리지 않는다. 어긋난 칸을 알려 주고 한 번만 더 묻는다."""
    def ask(problems=()):
        before = monotonic()
        if before > until:
            raise TimeoutError("자료 맞춰 보기 시간 초과")
        try:
            differences, wrong = doc_compare.compare(payload, model=model, problems=problems)
        finally:
            stats["seconds"].append(round(monotonic() - before, 3))
        checked = [(difference, check(difference, payload, index)) for difference in differences]
        stats["dropped"] += [difference.model_dump(mode="json") for difference, item in checked if not item]
        return [item for _, item in checked if item], [*wrong, *_misquoted(differences, payload, index)][:20]

    found, wrong = ask()
    if wrong:
        stats["reasked"] += 1
        try:
            again, still = ask(wrong)
            if len(again) >= len(found):  # 고치지 않고 지운 답은 쓰지 않는다
                found, wrong = again, still
        except (ModelError, TimeoutError):
            if not found:
                raise
    if wrong and not found:  # 엇갈렸다고는 했는데 어디인지 끝내 못 옮겼다. 없다고 넘기지 않는다
        raise ValueError("자료 맞춰 보기 답이 원문과 달라요")
    return found


def extract(new, others, names=(), *, model=None, stats=None):
    """새 자료 하나를 쓰고 있는 자료들과 맞춰 본다. 엇갈린 곳 목록과 못 본 자료 수를 돌려준다."""
    payloads, index, skipped = prepare(new, others, names)
    stats = {} if stats is None else stats
    stats.update(calls=len(payloads), skipped=skipped, dropped=[], seconds=[], reasked=0)
    # 배정을 쥔 5분 안에 끝낸다. 부르기 하나는 끊겨서 다시 하는 것까지 길어야 138초다.
    until = monotonic() + 150
    return [item for payload in payloads for item in _answer(payload, index, model, stats, until)], skipped
