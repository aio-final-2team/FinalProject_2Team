"""[제안] DB 의존성 없이 날짜 추출·반 범위를 두 백엔드에 같이 적용해요."""

import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from functools import cache, lru_cache
from uuid import uuid5

from agents.dates import dated
from agents.guardrails.injection import suspicious_chunk
from app.core import schedule
from app.core.errors import ApiError
from app.core.schedule import KST, deliver_after, working_day
from app.modules.documents.conflicts import extract_facts
from app.modules.documents.parsing import Chunk, DocumentMeta, ParsedDocument


def affects_calendar(*doc_types):
    return any(kind in ("schedule", "notice") for kind in doc_types)


def parsed_document(doc):
    meta = {k: doc[k] for k in ("title", "doc_type", "visibility", "source", "is_virtual")}
    meta["effective_from"] = doc["effective_from"] or doc["created_at"].astimezone(KST).date()
    return ParsedDocument(DocumentMeta(id=str(doc["id"]), kindergarten_id=str(doc["org_id"]),
                          classroom_keys=tuple(map(str, doc["classroom_ids"])), **meta), "", doc["content_sha256"],
                          tuple(Chunk(c["chunk_index"], c["location"] or "", c["content"]) for c in doc["chunks"]))


@lru_cache(maxsize=256)
def _dates(parsed):
    """자료 글이 그대로면 답도 같아서, 달력을 열 때마다 다시 찾지 않고 기억해 둬요."""
    chunks = tuple(c for c in parsed.chunks if not suspicious_chunk(c.content))
    found = []
    for fact in extract_facts(replace(parsed, chunks=chunks)):
        if fact.kind == "date":
            first, span, last = fact.value.partition("~")
            found.append((fact, date.fromisoformat(first), date.fromisoformat(last) if span else None))
    return tuple(found)


def _sees(user, doc, classes):
    """학부모는 교직원 전용 자료를 못 보고, 원장이 아니면 자기 반(담임)·아이 반(학부모) 자료와 원 전체 자료만 봐요."""
    return doc["org_id"] == user.org_id and not (user.role == "parent" and doc["visibility"] == "staff") and not (
        user.role != "director" and doc["classroom_ids"] and not set(classes).intersection(doc["classroom_ids"]))


def _classes(user):
    from app import backend

    return (backend.users.classroom_ids_of(user.id) if user.role == "teacher" else
            [c.classroom_id for c in backend.users.children_of(user.id)] if user.role == "parent" else [])


def _name(row):
    return re.sub(r"\s+", "", row["title"])


def confirmed_item(event):
    source = {"document_id": event["document_id"], "document_title": event["document_title"], "location": ""}
    return {"date": event["date"], "end_date": event["end_date"], "title": event["title"], **source,
            "sources": [source], "conflict": False, "conflict_dates": [], "confirmed": True,
            "event_id": event["id"], "closed": event["closed"]}


def carried(events, parsed):
    """자료를 새 판으로 바꿀 때 옮길 확인한 일정이에요. 새 판에도 같은 날짜(끝날까지)·같은 이름 줄이 있는 것만 옮겨요.
    없거나 날짜가 바뀐 것은 사람이 새 판을 보고 다시 확인해요. 쉬는 날은 원 전체 자료에만 남아요."""
    lines = {(day, until, _name({"title": fact.label})) for fact, day, until in _dates(parsed)}
    return [e for e in events if (e["date"], e["end_date"], _name(e)) in lines
            and not (e["closed"] and parsed.meta.classroom_keys)]


CLOSED_DAYS_SPAN = 366
CLOSED_MAX_DAYS = 60  # 쉬는 날 한 건의 길이(시작·끝 포함). 연도를 잘못 적은 기간이 상담 후보·다음 등원일을 지우지 않게 해요
# 원이 쉬는 날(휴원·방학)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28).
# 담임도 하게 되돌리려면 여기와 화면의 CLOSED_DAY_ROLES(apps/web/src/domain/calendar.ts)에 "teacher"를 더하면 돼요.
CLOSED_DAY_ROLES = frozenset({"director"})


def check_closed_day(user, *closed):
    """쉬는 날을 새로 정하거나, 쉬는 날이던 일정을 보통 일정으로 바꾸거나 지울 때 원장님인지 봐요."""
    if any(closed) and user.role not in CLOSED_DAY_ROLES:
        raise ApiError(403, "FORBIDDEN_ROLE", "쉬는 날(휴원·방학)은 원장님만 정하거나 취소할 수 있어요.")


def check_replaced(before, old, target, body):
    """옮기기 전에 봐요. 화면이 본 값 그대로면 None(옮겨도 됨), 이미 이대로 옮겨져 있으면 그 일정, 다르게 바뀌었으면 409예요.
    같은 자료·이름의 일정만 옮겨요. 다른 자료의 일정이면 지금 값도 알려 주지 않아요."""
    def same(event, values):
        return all(event[key] == values[key] for key in ("date", "end_date", "closed"))

    if old is not None and (old["document_id"], old["title"]) != (body["document_id"], body["title"]):
        old = None
    if old is not None and same(old, before):
        if target is not None and target["id"] != old["id"] and not same(target, body):
            raise event_changed(target)  # 옮길 날에 다른 값의 같은 이름 일정이 이미 있으면 덮어쓰지 않아요
        return None
    if target is not None and same(target, body):
        return target
    raise event_changed(old or target)


def event_changed(event):
    return ApiError(409, "EVENT_CHANGED", current=event and {
        key: event[key] for key in ("title", "date", "end_date", "closed")})


def closed_days(events, start, end):
    """조회 구간 안의 원 쉬는 날이에요. 판단은 schedule.school_day 하나만 써요.
    화면은 한두 달씩 물어요. 내부에서 전체 기간(date.min~max)으로 부를 때를 생각해 앞 1년(CLOSED_DAYS_SPAN)만 세요."""
    if (end - start).days >= CLOSED_DAYS_SPAN:
        end = start + timedelta(days=CLOSED_DAYS_SPAN - 1)
    closed = [(e["date"], e["end_date"]) for e in events if e["closed"]]
    return [start + timedelta(days=n) for n in range((end - start).days + 1)
            if not schedule.school_day(start + timedelta(days=n), closed)]


def items(user, documents, start, end, events=(), lost=frozenset()):
    """학부모에겐 선생님·원장이 확인한 일정만 줘요. 교직원에겐 그 위에 자료에서 찾은 확인 전 후보(confirmed=false)를 더해요.
    쉬는 날(closed_days)은 원 전체의 확인된 쉬는 날로 정해요. lost는 사람이 맞지 않다고 고른 (자료, 원문 줄, 날짜)예요."""
    classes = _classes(user)
    mine = [e for e in events if _sees(user, e, classes)]
    if user.role == "parent":
        from app.modules.documents.public_title import public_title

        mine = [e | {"document_title": public_title(e.get("doc_type", ""), e.get("effective_from"))} for e in mine]
    confirmed = [confirmed_item(e) for e in mine if e["date"] <= end and (e["end_date"] or e["date"]) >= start]
    found = []
    for doc in documents if user.role != "parent" else ():
        if doc["status"] != "active" or doc["ingest_status"] != "succeeded" or not affects_calendar(doc["doc_type"]) \
                or not _sees(user, doc, classes):
            continue
        for fact, day, until in _dates(parsed_document(doc)):
            if day <= end and (until or day) >= start and (fact.document_id, fact.text, str(day)) not in lost:
                found.append({"date": day, "end_date": until, "title": fact.label, "document_id": doc["id"],
                              "document_title": fact.document_title, "location": fact.location})
    found.sort(key=lambda r: (r["date"], r["title"], r["document_title"], r["location"]))
    # 확인한 일정과 같은 날·같은 이름, 또는 그 날짜와 엇갈리던 같은 이름 후보는 이미 사람이 정했으니 빼요.
    # 다른 달에 확인한 같은 이름 행사는 이번 엇갈림을 정한 것이 아니라서 후보를 남겨요.
    done = {(e["date"], _name(e)) for e in mine}
    candidates = [row | {"confirmed": False, "event_id": None, "closed": False} for row in merged(found)
                  if not any((day, _name(row)) in done for day in (row["date"], *row["conflict_dates"]))]
    result = sorted(confirmed + candidates, key=lambda r: (r["date"], not r["confirmed"], r["title"]))
    return {"items": result, "closed_days": closed_days(events, start, end)}


def _times(day):
    opening, closing = schedule.settings.work_hours
    previous = day - timedelta(days=1)
    while not working_day(previous):
        previous -= timedelta(days=1)
    start = datetime.combine(previous, opening, KST)
    yield "supplies", "준비물", start
    yield "eve", "전날 안내", max(start, datetime.combine(previous, closing, KST) - timedelta(hours=2))
    yield "event", "당일 일정", datetime.combine(day, opening, KST)


def reminders(documents, teachers, now, *, lookup, connection=None, lost=frozenset()):
    """활성 자료를 달력과 같이 합쳐 교사 확인만 예약한다. 보호자 안내는 사람이 결정한다."""
    from agents.compare.design_a.ports import event_check

    rows = []
    for doc in documents:
        if not affects_calendar(doc.meta.doc_type) or doc.meta.source != "uploaded":
            continue
        for fact, day, until in _dates(doc):
            if day < now.date() or not fact.label or (fact.document_id, fact.text, str(day)) in lost:
                continue
            source = dict(id=fact.document_id, source=doc.meta.doc_type, content=fact.text)
            rows.append(dict(date=day, end_date=until, title=fact.label, document_id=fact.document_id,
                             document_title=fact.document_title, location=fact.location, rooms=doc.meta.classroom_keys,
                             invalid=bool(event_check([source], fact.text, day)["conflicts"])))
    # 같은 일정이 여러 자료에 있으면 요일 충돌이 있는 자료가 한 건이라도 있는지 먼저 본다.
    rows.sort(key=lambda row: (not row["invalid"], row["rooms"], row["document_id"]))

    @cache
    def by_room(room):
        # 같은 교사가 맡더라도 서로 다른 반의 동명 행사는 충돌하지 않는다.
        return merged(r for r in rows if not r["rooms"] or room in r["rooms"])

    quiet_hours = cache(lookup)
    result = {}
    for teacher in teachers:
        uid = teacher["id"]
        rooms = {str(c["id"]) for c in teacher["classrooms"]}
        events = (event for room in rooms or {None} for event in by_room(room))
        for event in events:
            if event["conflict"] or event["invalid"]:
                continue
            day, title = event["date"], event["title"]
            audience = ",".join(sorted(event["rooms"])) or "all"
            event_id = uuid5(uid, f"{day}:{event['end_date']}:{''.join(title.split())}")
            for stage, task, at in _times(day):
                after = deliver_after(max(at, now), "teacher", user_id=uid, connection=connection, lookup=quiet_hours)
                if after.date() > day or (stage != "event" and after.date() == day):
                    continue
                key = f"calendar:{audience}:{event_id}:{stage}"
                result[key] = dict(recipient_id=uid, kind="needs_info", title=f"행사 {task} 확인",
                                   body=f"{dated(day)} {title} · {task} 확인이 필요해요.", deliver_after=after,
                                   dedupe_key=key)
    return result


def merged(rows):
    """같은 날·같은 기간·같은 이름(띄어쓰기 무시)은 한 줄로 합치고, 이름이 같은데 시작일이 다르면 표시해요.

    기존 칸은 정렬 순서상 첫 자료로 채우고 모든 자료는 sources에 담아요. 시작일이 다르면 어느 쪽이 맞는지
    알 수 없어서 둘 다 남기고 conflict·conflict_dates로 알려요(기준은 clashing). 비교는 조회 구간 안에 나온 일정끼리만 해요."""
    groups, starts = {}, {}
    for row in rows:
        name = _name(row)
        item = groups.setdefault((row["date"], row["end_date"], name), row | {"sources": []})
        source = {k: row[k] for k in ("document_id", "document_title", "location")}
        if source not in item["sources"]:
            item["sources"].append(source)
        starts.setdefault(name, {}).setdefault(row["date"], set()).add(row["document_id"])
    for (day, _, name), item in groups.items():
        days = clashing(starts[name], day)
        item["conflict"], item["conflict_dates"] = bool(days), days
    return list(groups.values())


CLASH_DAYS = 14  # 같은 행사를 이만큼 안의 다른 날로 적은 자료끼리만 충돌로 봐요


def clashing(by_day, day):
    """다른 자료가 같은 행사를 2주 안의 다른 날로 적었으면 그 날짜들을 돌려줘요.
    한 자료 안의 날짜끼리(매주 숲 체험)나 두 자료가 똑같이 적은 반복 행사는 충돌이 아니에요.
    자료마다 서로 가장 가까운 날짜끼리만 짝지어, 12/03·12/10을 적은 자료와 12/11을 적은 자료는 12/10·12/11만 충돌이에요."""
    dates = {}
    for d, docs in by_day.items():
        for doc in docs:
            dates.setdefault(doc, set()).add(d)

    def nearest(doc, target):
        gap = min(abs((d - target).days) for d in dates[doc])
        return {d for d in dates[doc] if abs((d - target).days) == gap}

    found = {d for d in by_day if d != day and abs((d - day).days) <= CLASH_DAYS
             and any(d in nearest(there, day) and day in nearest(here, d)
                     for here in by_day[day] - by_day[d] for there in by_day[d] - by_day[day])}
    return sorted(found | {day}) if found else []
