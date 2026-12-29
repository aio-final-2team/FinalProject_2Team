"""답 쓰기가 읽는 원 일정과 식단. 날짜로 장부를 읽고, 근거는 그 날이 적힌 자료 조각으로 준다.

낱말로 찾지 않는다. 기간은 AI가 고르고, 물은 행사가 무엇인지도 돌려받은 목록에서 AI가 알아본다.
day_lines는 코드가 장부와 달력을 보고 적은 사실이고, 인용은 조각에 담은 원문 줄로 한다."""

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import text

from agents.graphs.answer import day_label
from agents.graphs.gather import MAX_CANDIDATES
from agents.graphs.missed_reads import missed
from app.core.calendar import disputed
from app.core.schedule import next_school_day, school_day
from app.modules.documents import calendar, menu_book

EVENT_LINES = 60


def _month_day(day):
    return f"{day.year}년 {day.month}월 {day.day}일"


def _open_on(first, last):
    """확인한 쉬는 날을 빼고 달력만 봤을 때 그 사이에 원이 여는 날이 있는지."""
    return any(school_day(first + timedelta(days=n), ()) for n in range(((last or first) - first).days + 1))


def _event_fact(rows, checking):
    """행사 하나의 사실 한 줄. 매주 하는 일은 회마다 적지 않고 기간과 요일로 적는다."""
    first, at = rows[0], rows[0]["evidence"]
    if checking:
        return f"{first['title']}: 자료마다 다르게 적혀 있어 원에 확인 중이다. 어느 날이라고 말하지 않는다"
    known = "원이 확인했다" if first["status"] == "confirmed" else "자료에 적힌 대로고 원이 확인하기 전이다"
    if "series" in at:
        return f"{first['title']}: {at['first']}부터 {at['last']}까지 매주 {'·'.join(at['weekdays'])}요일. {known}"
    spans = dict.fromkeys(day_label(row["date"]) + (f"부터 {day_label(row['end_date'])}까지" if row["end_date"] else "") for row in rows)
    # 쉬는 날을 잘못 안내하면 아이가 원에 못 온다. 원이 확인했거나 달력이 쉬는 날일 때만 쉰다고 적는다
    shut = first["closed"] and (first["status"] == "confirmed" or not _open_on(first["date"], first["end_date"]))
    doubt = ". 쉬는 날이라고 단정하지 않는다" if first["closed"] and not shut else ""
    return f"{first['title']}: {', '.join(spans)}{' 원이 쉬는 날' if shut else ''}. {known}{doubt}"


def pick_events(rows, checks, today):
    """행사 한 번을 한 줄로 묶어 EVENT_LINES줄까지 고른다. (고른 묶음과 사실, 못 담은 기간).
    앞으로 있을 일을 가까운 날부터 담고 남는 자리에 지난 일을 최근 것부터 담아서, 못 담은 기간이 한 덩어리다."""
    open_checks, groups = disputed(rows, checks), defaultdict(list)
    for row in sorted(rows, key=lambda row: (row["status"] != "confirmed", row["date"])):
        group = groups[row["evidence"].get("series") or row["occasion"]]
        if not group or group[0]["status"] == row["status"]:  # 사람이 날을 정한 행사는 정한 날만 쓴다
            group.append(row)

    def end(row):
        return row["end_date"] or row["date"]

    ahead, past = [], []
    for group in groups.values():
        following = [row["date"] for row in group if end(row) >= today]
        ahead.append((min(following), group)) if following else past.append((max(map(end, group)), group))
    ahead.sort(key=lambda one: one[0])
    past.sort(key=lambda one: one[0], reverse=True)
    kept = ahead[:EVENT_LINES]
    older = past[:EVENT_LINES - len(kept)]
    left = []
    if more := len(ahead) - len(kept):
        left.append(f"{_month_day(kept[-1][0])} 뒤 원 일정 {more}건")
    if more := len(past) - len(older):
        left.append(f"{_month_day(older[-1][0] if older else today)} 전 원 일정 {more}건")
    return [(group, _event_fact(group, any(row["id"] in open_checks for row in group))) for _, group in [*kept, *older]], left


def _bodies(conn, org, rows):
    """장부 줄이 나온 자료의 조각 원문. {자료 번호: {조각 순서: (조각 번호, 줄들)}}"""
    bodies = defaultdict(dict)
    for doc, index, key, content in conn.execute(text("""
        SELECT document_id,chunk_index,id,content FROM document_chunks WHERE org_id=:org AND document_id=ANY(:docs) ORDER BY chunk_index
    """), dict(org=org, docs=list({row["document_id"] for row in rows}))):
        bodies[doc][index] = key, content.splitlines()
    return bodies


def _place(body, at, name=""):
    """(조각 번호, 줄 번호, 원문 줄). 사람이 직접 넣어 줄을 모르는 것은 이름이 적힌 조각이나 첫 조각이고 줄은 비운다."""
    if at.get("chunk") in body:
        key, lines = body[at["chunk"]]
        return key, at["line"], lines[at["line"] - 1]
    key = next((key for key, lines in body.values() if name and name in "\n".join(lines)), next(iter(body.values()))[0])
    return key, 0, None


def _sources(found, chunks):
    """((조각 번호, 줄 번호, 원문 줄), 사실) 목록을 조각마다 묶는다. 조각이 적거나 줄을 모르면 통째로 준다."""
    grouped = defaultdict(list)
    for (key, number, line), fact in found:
        grouped[key].append((number, line, fact))
    result = []
    for key, rows in grouped.items():
        chunk, lines = chunks[key], dict(sorted((number, line) for number, line, _ in rows))
        content = chunk["content"] if 0 in lines or len(grouped) <= MAX_CANDIDATES else "\n".join(lines.values())
        # 조각을 통째로 담아도 사람이 틀렸다고 고른 줄은 다른 행사의 근거로 다시 들어오지 않는다.
        for line in chunk.get("open_lines", ()):
            if line["state"] == "바뀜":
                content = content.replace(line["text"], "")
        result.append({name: chunk[name] for name in ("chunk_id", "document_title", "effective_from")}
                      | {"location": chunk["location"] or "본문", "score": 1.0, "day_lines": list(dict.fromkeys(fact for *_, fact in rows)),
                         "content": content}
                      | ({"audience_lines": chunk["audience_lines"]} if chunk.get("audience_lines") else {})
                      | ({"open_lines": chunk["open_lines"]} if chunk.get("open_lines") else {}))
    return result


def _open(places, read):
    """열어도 되는 조각과, 거기 그대로 있는 줄만 남긴다. 시키는 말처럼 보여 뺀 문단의 줄도 여기서 빠진다."""
    chunks = read(sorted({key for key, *_ in places.values()}))
    return chunks, {name: place for name, place in places.items()
                    if place[0] in chunks and (place[2] is None or place[2] in chunks[place[0]]["content"])}


def events(conn, org, first, last, today, read, *, closed=False, confirmed_closed=False):
    """기간에 걸친 원 일정. closed면 원이 확인한 쉬는 날만이다. read(조각 번호들)는 지금 이 사람에게 열어도 되는 조각만 {번호: 조각}으로 준다."""
    rows, checks = calendar.ledger(conn, org)
    rows = [row for row in rows if row["date"] <= last and (row["end_date"] or row["date"]) >= first
            and (not closed or row["closed"])
            and (not (closed or confirmed_closed) or not row["closed"] or row["status"] == "confirmed")]
    bodies = _bodies(conn, org, rows)
    chunks, places = _open({row["id"]: _place(bodies[row["document_id"]], row["evidence"], row["title"])
                            for row in rows if row["document_id"] in bodies}, read)
    picked, left = pick_events([row for row in rows if row["id"] in places], checks, today)
    for name in left:
        missed(name)
    return _sources([(places[row["id"]], fact) for group, fact in picked for row in group], chunks)


def _dish(dish):
    foods = "·".join(name for name in dish["names"].values() if name)
    return dish["name"] + (f"({foods})" if foods else "")


def meals(conn, org, room, first, last, read, *, staff=False):
    """기간의 식단. 끼니마다 사실 한 줄이고, 자료끼리 다르거나 못 읽은 끼니는 확인 중이라고 적는다."""
    rows = menu_book.fetch(conn, org, room, first, last, staff=staff)
    closed, bodies = calendar.closed_spans(conn, org), _bodies(conn, org, rows)
    chunks, places = _open({(row["id"], n): _place(bodies[row["document_id"]], line) for row in rows if row["document_id"] in bodies
                            for n, line in enumerate(row["evidence"].get("lines") or [{}])}, read)
    found = []
    for day in (first + timedelta(days=n) for n in range((last - first).days + 1)):
        if not school_day(day, closed):
            continue
        served, missing = menu_book.select_day(rows, day)
        facts = {meal["meal"]: (meal["document_id"], ", ".join(map(_dish, meal["dishes"]))) for meal in served}
        for meal, (doc, food) in (facts | dict.fromkeys(missing, (None, "원에 확인 중이다. 무엇이 나온다고 말하지 않는다"))).items():
            here = {row["id"] for row in rows if (row["day"], row["meal"]) == (day, meal) and doc in (None, row["document_id"])}
            found += [(place, f"{day_label(day)} {meal}: {food}") for (key, _), place in places.items() if key in here]
    return _sources(found, chunks)


def nearby(conn, org, room, today, read, *, staff=False):
    """도구를 못 골랐을 때 접수일부터 31일 일정과 오늘·다음 등원일 식단을 읽는다."""
    following = next_school_day(today, calendar.closed_spans(conn, org))
    days = dict.fromkeys((today, following))
    return [*events(conn, org, today, today + timedelta(days=30), today, read, confirmed_closed=True),
            *(row for day in days for row in meals(conn, org, room, day, day, read, staff=staff))]
