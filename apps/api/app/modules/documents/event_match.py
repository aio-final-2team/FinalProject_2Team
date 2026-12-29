"""자료마다 옮긴 일정을 행사 한 번으로 묶는다. 같은 행사인지는 스케줄 담당이, 날이 같은지는 달력이 정한다."""

from datetime import timedelta
from time import monotonic

from sqlalchemy import text

from agents import event_match
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import ModelError
from app.core.memory_rules import mask_child_names
from app.modules.documents import calendar
from app.modules.documents.compare_check import value_key

MAX_OLD, SPAN, ASK_AGAIN = 300, timedelta(days=366), 20
KINDS = {"event": "행사", "period": "기간·마감"}


def _name(row):
    return "".join(row["title"].split())


def _here(row, doc):
    """이 자료로 옮겨 왔거나 사람이 직접 넣어서 원문 줄이 아직 이어지지 않은 확인한 일정."""
    return row["document_id"] == doc and row["status"] == "confirmed" and "chunk" not in row["evidence"]


def _lines(rows, start, names):
    """매주 하는 일은 한 줄로 묶는다. (AI에 보낼 줄들, 번호 → 장부 줄들)"""
    groups, shown = {}, []
    for row in rows:
        groups.setdefault(row["evidence"].get("series") or row["id"], []).append(row)
    index = {}
    for n, group in enumerate(groups.values(), start):
        first, last, weekly = group[0], group[-1], len(group) > 1
        index[n] = group
        clean = lambda value: mask_sensitive(mask_child_names(value or "", names))  # noqa: E731
        shown.append(dict(id=n, name=clean(first["title"]), date=str(first["date"]),
                          end=str(last["date"]) if weekly else first["end_date"] and str(first["end_date"]),
                          weekdays=first["evidence"].get("weekdays", []) if weekly else [],
                          kind="쉬는 날" if first["closed"] else KINDS[first["kind"]], document=clean(first["document_title"]),
                          rooms=first.get("rooms", []), quote=clean(first["evidence"].get("quote"))))
    return shown, index


def extract(new, old, names=(), *, model=None, stats=None, choose=None):
    """같은 행사 한 번으로 묶을 (새 줄들, 있던 줄들) 짝."""
    stats = {} if stats is None else stats
    choose = [] if choose is None else choose
    stats.update(seconds=[], asked_again=0, doubtful=0)
    if not new or not old:
        return []
    middle = min(row["date"] for row in new)
    old = sorted(sorted(old, key=lambda row: abs(row["date"] - middle))[:MAX_OLD], key=lambda row: row["date"])
    lines, news = _lines(new, 1, names)
    others, olds = _lines(old, len(news) + 1, names)
    data, until = dict(new=lines, old=others), monotonic() + 60

    def ask(run, *, retry=True):
        for again in ((False, True) if retry else (True,)):  # 첫 맞추기의 꼴이 틀리면 한 번만 다시 묻는다
            before = monotonic()
            if before > until:
                raise TimeoutError("일정 묶기 시간 초과")
            try:
                return run()
            except ModelError as error:
                if again or not error.format:
                    raise
            finally:
                stats["seconds"].append(round(monotonic() - before, 3))

    def overlap(n, o):
        here, there = news[n][0].get("classroom_ids") or (), olds[o][0].get("classroom_ids") or ()
        return not here or not there or bool(set(here) & set(there))

    pairs = {(n, o) for n, o in ask(lambda: event_match.match(data, model=model)) if n in news and o in olds and overlap(n, o)}
    unlike = sorted((n, o) for n, o in pairs if _name(news[n][0]) != _name(olds[o][0]))
    # 이름이 똑같은데 다른 행사라고 한 짝은 한 번 더 본다. 매주 하는 일은 회마다 다른 것이 맞아 뺀다.
    alike = sorted(((n, o) for n in news for o in olds if (n, o) not in pairs and len(news[n]) == len(olds[o]) == 1
                    and overlap(n, o) and _name(news[n][0]) == _name(olds[o][0])),
                   key=lambda pair: abs(news[pair[0]][0]["date"] - olds[pair[1]][0]["date"]))[:ASK_AGAIN]
    if alike or unlike:
        stats["asked_again"] = len(alike) + len(unlike)
        try:
            same = ask(lambda: event_match.confirm(data, unlike + alike, model=model), retry=not unlike)
        except (ModelError, TimeoutError):
            if not unlike:
                raise
            same = set()
        pairs |= same & set(alike)
        disputed = set(unlike) - same
        pairs -= disputed
        choose.extend((news[n], olds[o]) for n, o in sorted(disputed))
        stats["doubtful"] += len(disputed)
    kept = []
    for n, o in sorted(pairs):
        # 한 줄이 한 자료의 서로 다른 두 행사에 붙으면 어느 쪽인지 알 수 없다
        rivals = [other for m, other in pairs if m == n and other != o and olds[other][0]["document_id"] == olds[o][0]["document_id"]
                  and olds[other][0]["occasion"] != olds[o][0]["occasion"]]
        rivals += [m for m, other in pairs if other == o and m != n and news[m][0]["occasion"] != news[n][0]["occasion"]]
        if rivals:
            stats["doubtful"] += 1
        else:
            kept.append((news[n], olds[o]))
    return kept


def differs(one, other):
    """같은 행사인데 날이 달라 사람이 골라야 하는지. 기간 안의 하루를 적은 것은 같은 말이다."""
    if (one["date"], one["end_date"]) == (other["date"], other["end_date"]):
        return False
    return not any(day["end_date"] is None and span["end_date"] and span["date"] <= day["date"] <= span["end_date"]
                   for day, span in ((one, other), (other, one)))


def twins(group, other):
    """묶을 줄의 짝. 매주 하는 일은 같은 날끼리만 묶고, 한 번 하는 일은 날이 달라도 묶는다."""
    if len(group) == len(other) == 1:
        return [(group[0], other[0])]
    days = {(row["date"], row["end_date"]): row for row in other}
    return [(row, days[row["date"], row["end_date"]]) for row in group if (row["date"], row["end_date"]) in days]


def materials(conn, org, doc, rooms):
    """맞춰 볼 일정. 새 자료의 확인 전 줄과, 맞춰 보는 자료들의 줄·이 자료로 옮겨 온 확인한 일정. rooms는 {자료 번호: 받는 반 이름들}."""
    rows = calendar.events(conn, org, calendar.READ)
    for row in rows:
        row["rooms"] = rooms.get(row["document_id"], [])
    new = [row for row in rows if row["document_id"] == doc and row["status"] == "pending"]
    if not new:
        return [], []
    first, last = min(row["date"] for row in new) - SPAN, max(row["date"] for row in new) + SPAN
    return new, [row for row in rows if first <= row["date"] <= last and (
        _here(row, doc) if row["document_id"] == doc else row["document_id"] in rooms)]


def _entry(row, start, by_end):
    at = row["evidence"]
    value = at["until"] if by_end and at.get("until") else at["when"]
    return dict(document_id=str(row["document_id"]), chunk=at["chunk"], line=at["line"], value=value, quote=at["quote"],
                key=value_key(value, start), days=[str(day) for day in (row["date"], row["end_date"]) if day])


def conflicts(pairs, starts, found, *, choose=()):
    """날이 다르게 적힌 짝을 자료 맞춰 보기의 엇갈림(found)에 더한다. 한 줄이라도 이미 물은 엇갈림이면 나머지 줄만 거기에 붙인다."""
    def held(entries, entry, *keys):
        return any(all(e[key] == entry[key] for key in keys) and set(e["days"]) & set(entry["days"]) for e in entries)

    for group, other in [*pairs, *choose]:
        uncertain = (group, other) in choose
        for one, there in twins(group, other):
            if uncertain and any("chunk" not in row["evidence"] for row in (one, there)):
                raise ValueError("같은 행사인지 사람이 고를 원문 줄이 없어요")
            if (not uncertain and not differs(one, there)) or "chunk" not in one["evidence"] or "chunk" not in there["evidence"]:
                continue
            by_end = one["date"] == there["date"]
            sides = {side: _entry(row, starts[row["document_id"]], by_end) for side, row in (("new", one), ("old", there))}
            for item in found:
                lines = [held(item[side], entry, "document_id", "chunk", "line") for side, entry in sides.items()]
                if any(lines) and all(held(item[side], entry, "document_id") for side, entry in sides.items()):
                    for (side, entry), there_already in zip(sides.items(), lines, strict=True):
                        item[side] += [] if there_already else [entry]
                    break
            else:
                found.append(dict(what=f"{there['title']} / {one['title']}" if uncertain else there["title"], closed=one["closed"] or there["closed"],
                                  **{side: [entry] for side, entry in sides.items()}))


def _site(at, document):
    return str(document), at.get("chunk"), at.get("line")


def _apart(conn, org):
    """사람이 둘 다 맞다고 해서 서로 다른 행사로 갈라 둔 원문 줄들. (한쪽 줄들, 다른 쪽 줄들)"""
    return [tuple({_site(f, f["document_id"]) for f in facts if f["side"] == side} for side in ("new", "old"))
            for facts in conn.scalars(text("""
                SELECT facts FROM event_checks WHERE org_id=:org AND classroom_id IS NULL AND choice='both'
            """), {"org": org})]


def link(conn, org, doc, pairs):
    """같은 행사는 번호를 같이 쓴다. AI가 보는 사이 확인하거나 지운 줄은 지금 모습으로 다시 본다."""
    calendar.lock(conn, org)
    live, apart = {row["id"]: row for row in calendar.events(conn, org, calendar.READ)}, _apart(conn, org)

    def group(row):
        return {_site(other["evidence"], other["document_id"]) for other in live.values() if other["occasion"] == row["occasion"]}

    # 날이 같은 짝부터 묶는다. 갈라 둔 두 행사와 다 닮은 줄은 자기 날의 행사로 간다
    for one, there in sorted((twin for new, old in pairs for twin in twins(new, old)), key=lambda twin: differs(*twin)):
        one, there = live.get(one["id"]), live.get(there["id"])
        if not one or not there:
            continue
        mine, theirs = group(one), group(there)
        if any(mine & a and theirs & b or mine & b and theirs & a for a, b in apart):
            continue
        args = dict(org=org, one=one["id"], there=there["id"], old=there["occasion"], new=one["occasion"])
        if one["status"] == "pending" and _here(there, doc) and (one["date"], one["end_date"]) == (there["date"], there["end_date"]):
            conn.execute(text("""
                UPDATE org_events SET evidence=(SELECT evidence FROM org_events WHERE id=:one) WHERE id=:there
            """), args)
            conn.execute(text("DELETE FROM org_events WHERE id=:one"), args)
            there["evidence"] = live.pop(one["id"])["evidence"]
            continue
        conn.execute(text("UPDATE org_events SET occasion=:old WHERE org_id=:org AND occasion=:new"), args)
        for row in live.values():
            if row["occasion"] == args["new"]:
                row["occasion"] = args["old"]
