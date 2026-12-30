"""[제안] 원 일정 장부(org_events)를 읽는 한 가지 규칙이에요. DB 의존성 없이 두 백엔드에 같이 적용해요.

장부에는 AI가 자료에서 옮긴 확인 전 줄(pending)과 사람이 확인한 줄(confirmed)이 있어요. 같은 행사 한 번은 자료가 여럿이어도
occasion 번호가 같아요. 다르게 적힌 줄은 자료 맞춰 보기의 엇갈림(checks)으로 와요."""

from datetime import datetime, timedelta
from functools import cache
from uuid import uuid5

from agents.dates import dated
from app.core import schedule
from app.core.errors import ApiError
from app.core.schedule import KST, deliver_after, working_day


def _sees(user, doc, classes):
    """학부모는 교직원 전용 자료를 못 보고, 원장이 아니면 자기 반(담임)·아이 반(학부모) 자료와 원 전체 자료만 봐요."""
    return doc["org_id"] == user.org_id and not (user.role == "parent" and doc["visibility"] == "staff") and not (
        user.role != "director" and doc["classroom_ids"] and not set(classes).intersection(doc["classroom_ids"]))


def _classes(user):
    from app import backend

    return (backend.users.classroom_ids_of(user.id) if user.role == "teacher" else
            [c.classroom_id for c in backend.users.children_of(user.id)] if user.role == "parent" else [])


def _line(event, fact, *, closed=None):
    """엇갈림의 원문 줄이 이 일정을 옮긴 줄인지 봐요. 시작일이나 끝날이 그 줄의 날이어야 해요.
    시드·바꾸기·수동 등록처럼 chunk/line이 없는 확정 일정도 같은 문서·날짜(+쉬는 날 여부)로 대조해요."""
    at = event["evidence"]
    if str(event["document_id"]) != fact["document_id"]:
        return False
    if not ({str(event["date"]), str(event["end_date"])} & set(fact["days"])):
        return False
    if at.get("chunk") is not None or at.get("line") is not None:
        return (at.get("chunk"), at.get("line")) == (fact["chunk"], fact["line"])
    return closed is None or bool(event["closed"]) == bool(closed)


def disputed(events, checks):
    """아직 고르지 않은 엇갈림에 걸린 일정이에요. {일정 번호: (엇갈림 번호, 그 줄들의 시작일)}로 줘요."""
    found = {}
    for check in checks:
        closed = check.get("closed")
        if closed is None and isinstance(check.get("conflicts"), list) and check["conflicts"]:
            closed = check["conflicts"][0].get("closed")
        rows = [e for e in events if any(_line(e, fact, closed=closed) for fact in check["facts"])]
        days = sorted({e["date"] for e in rows})
        found |= {e["id"]: (check["id"], days) for e in rows}
    return found


def closure_state(events, checks=()):
    """확정된 쉬는 날 일정과 아직 확인 중(미확정·엇갈림)인 쉬는 날 구간을 한 기준으로 정해요.
    - 엇갈림에 걸린 확정 휴원은 확정에서 빼고 확인 중으로 돌려요.
    - 원장이 이미 날짜를 확정한 행사(decided)의 다른 날 pending 줄은 확인 중에 넣지 않아요.
    - 교직원 전용 자료(visibility='staff')의 pending 줄은 학부모 안내에 섞지 않아요."""
    open_checks = disputed(events, checks)
    decided = {e["occasion"]: (e["date"], e["end_date"]) for e in events
               if e["status"] == "confirmed" and "chunk" in e.get("evidence", {})}
    confirmed = [e for e in events if e["closed"] and e["status"] == "confirmed" and e["id"] not in open_checks]
    checking = []
    for e in events:
        if not e["closed"]:
            continue
        if e["id"] in open_checks:
            if e.get("visibility") != "staff" or e["status"] == "confirmed":
                checking.append((e["date"], e["end_date"]))
            continue
        if e["status"] == "pending":
            if e.get("visibility") == "staff":
                continue
            span = (e["date"], e["end_date"])
            if decided.get(e["occasion"], span) != span:
                continue
            checking.append(span)
    return {
        "confirmed_events": confirmed,
        "confirmed_spans": [(e["date"], e["end_date"]) for e in confirmed],
        "checking_spans": checking,
        "disputed_confirmed_spans": [
            (e["date"], e["end_date"])
            for e in events
            if e["closed"] and e["status"] == "confirmed" and e["id"] in open_checks
        ],
    }


def confirmed_item(event):
    return _item([event], {})


def _item(rows, open_checks):
    """같은 행사 같은 날을 적은 줄들이 달력의 한 줄이에요. 확인한 줄이 있으면 맨 앞에 와요."""
    first, sources = rows[0], []
    for row in rows:
        source = {"document_id": row["document_id"], "document_title": row["document_title"], "location": row.get("location") or "",
                  "quote": row["evidence"].get("quote", "")}
        if source not in sources:
            sources.append(source)
    group, days = next((open_checks[r["id"]] for r in rows if r["id"] in open_checks), (None, []))
    confirmed = first["status"] == "confirmed"
    return {**{key: first[key] for key in ("date", "end_date", "title", "closed", "kind", "occasion")}, **sources[0],
            "series": first["evidence"].get("series"),
            "sources": sources, "conflict": group is not None, "conflict_dates": days, "conflict_group_id": group,
            "confirmed": confirmed, "event_id": first["id"] if confirmed else None,
            "candidate_id": None if confirmed else first["id"]}


CLOSED_DAYS_SPAN = 366
CLOSED_MAX_DAYS = 60  # 쉬는 날 한 건의 길이(시작·끝 포함). 연도를 잘못 적은 기간이 상담 후보·다음 등원일을 지우지 않게 해요
# 원이 쉬는 날(휴원·방학)은 모든 반의 상담 후보·다음 등원일·통학버스를 바꿔서 원장님만 정하고 취소해요(12/28).
# 담임도 하게 되돌리려면 여기와 화면의 CLOSED_DAY_ROLES(apps/web/src/domain/calendar.ts)에 "teacher"를 더하면 돼요.
CLOSED_DAY_ROLES = frozenset({"director"})


def check_closed_day(user, *closed):
    """쉬는 날을 새로 정하거나, 쉬는 날이던 일정을 보통 일정으로 바꾸거나 지울 때 원장님인지 봐요."""
    if any(closed) and user.role not in CLOSED_DAY_ROLES:
        raise ApiError(403, "FORBIDDEN_ROLE", "쉬는 날(휴원·방학)은 원장님만 정하거나 취소할 수 있어요.")


def check_event_change(user, classroom_ids=(), *, remove=False):
    """자료 접근 범위를 확인한 뒤, 내리기는 원장만·날짜 고치기는 담임의 반 자료도 허용해요."""
    if user.role != "director" and (user.role != "teacher" or remove or not classroom_ids):
        raise ApiError(403, "FORBIDDEN_ROLE", "원 일정은 원장님만 내릴 수 있어요." if remove else "원 전체 일정은 원장님이 고쳐요.")


def check_confirmed_change(user, event, body, classroom_ids):
    """이미 확인한 일정의 값이 달라질 때만 날짜 고치기로 봐요. 자료에서 옮긴 확인 전 줄은 담임도 맞다고 하거나 고쳐서 확인해요."""
    if event and event["status"] == "confirmed" and any(event[key] != body[key] for key in ("title", "date", "end_date", "closed")):
        check_event_change(user, classroom_ids)


def check_replaced(before, old, target, body):
    """옮기기 전에 봐요. 화면이 본 값 그대로면 None(옮겨도 됨), 이미 이대로 옮겨져 있으면 그 일정, 다르게 바뀌었으면 409예요.
    old는 부르는 쪽이 같은 자료나 같은 행사(occasion)의 일정인지 보고 줘요. 아니면 None이라 지금 값도 알려 주지 않아요."""
    def same(event, values):
        return all(event[key] == values[key] for key in ("date", "end_date", "closed"))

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


def closed_days(events, start, end, checks=()):
    """조회 구간 안의 원 쉬는 날이에요. 판단은 schedule.school_day 하나만 써요.
    날짜가 엇갈려 확인 중인 휴원(checks)은 확정 쉬는 날에서 빼요.
    화면은 한두 달씩 물어요. 내부에서 전체 기간(date.min~max)으로 부를 때를 생각해 앞 1년(CLOSED_DAYS_SPAN)만 세요."""
    if (end - start).days >= CLOSED_DAYS_SPAN:
        end = start + timedelta(days=CLOSED_DAYS_SPAN - 1)
    closed = closure_state(events, checks)["confirmed_spans"]
    return [start + timedelta(days=n) for n in range((end - start).days + 1)
            if not schedule.school_day(start + timedelta(days=n), closed)]


def items(user, events, start, end, checks=()):
    """학부모에겐 선생님·원장이 확인한 일정만 줘요. 날짜가 엇갈려 확인 중인 행사는 날짜 대신 이름만 checking에 담아요.
    교직원에겐 자료에서 옮긴 확인 전 후보(confirmed=false)를 더해요. 쉬는 날(closed_days)은 확인된 쉬는 날로만 정해요."""
    classes, open_checks = _classes(user), disputed(events, checks)
    mine = [e for e in events if _sees(user, e, classes)]
    checking = []
    if user.role == "parent":
        from app.modules.documents.public_title import public_title

        waiting = {open_checks[e["id"]][0]: {"id": open_checks[e["id"]][0], "title": e["title"]} for e in mine
                   if e["id"] in open_checks and any(start <= day <= end for day in open_checks[e["id"]][1])}
        checking = list(waiting.values())
        mine = [e | {"document_title": public_title(e.get("doc_type", ""), e.get("effective_from"))} for e in mine
                if e["status"] == "confirmed" and e["id"] not in open_checks]
    # 사람이 날을 정한 행사는 다른 날로 적힌 확인 전 줄을 다시 보이지 않아요.
    # 새 판에서 바뀌었거나 원문 줄이 이어지지 않은 일정은 엇갈림으로 묻지 못해서 두 날을 다 보여요.
    decided = {e["occasion"]: (e["date"], e["end_date"]) for e in mine
               if e["status"] == "confirmed" and "chunk" in e["evidence"]}
    groups = {}
    for e in sorted(mine, key=lambda e: e["status"] != "confirmed"):
        span = e["date"], e["end_date"]
        if e["status"] == "pending" and e["id"] not in open_checks and decided.get(e["occasion"], span) != span:
            continue
        if e["date"] <= end and (e["end_date"] or e["date"]) >= start:
            groups.setdefault((e["occasion"], span), []).append(e)
    rows = sorted((_item(group, open_checks) for group in groups.values()),
                  key=lambda r: (r["date"], not r["confirmed"], r["title"], r["document_title"], r["location"]))
    return {"items": rows, "closed_days": closed_days(events, start, end, checks), "checking": checking}


NAMED_DAYS = 31  # 행사 이름으로 말한 날을 찾을 앞뒤 범위예요. 요청의 할 날도 보낸 날~31일 뒤예요


def named_days(user, today):
    return days_around(user, today)[0]


def days_around(user, today):
    """(이름 붙은 날, 원이 쉬는 날). 쉬는 날은 주말·공휴일·확인한 휴원과 방학이고, 여러 날 투약·귀가에서 빼요. 보호자가 "개학날"처럼 행사 이름으로 말한 날을 AI가 찾을 수 있게, 보호자 달력에 보이는 일정의 이름과 날만 줘요.
    날짜가 엇갈려 확인 중인 행사는 달력처럼 빠져요."""
    from app import backend

    around = timedelta(days=NAMED_DAYS)
    rows, listed = [], backend.calendar.listing(user, today - around, today + around)
    for e in listed["items"]:
        row = {"name": e["title"], "from": dated(e["date"]), "to": dated(e["end_date"] or e["date"]), "closed": bool(e["closed"])}
        if row not in rows:
            rows.append(row)
    return rows, set(listed["closed_days"])


def meeting_days(user, events, checks=()):
    """보호자 모임이 피할 원 행사예요. 신청 기간·방학처럼 걸쳐 있는 일은 빼요. 날짜가 엇갈려 확인 중인 행사는 두 날을 다 담아요."""
    classes, open_checks = _classes(user), disputed(events, checks)
    return [e for e in events if e["kind"] == "event" and _sees(user, e, classes)
            and (e["status"] == "confirmed" or e["id"] in open_checks)]


def _times(day):
    opening, closing = schedule.settings.work_hours
    previous = day - timedelta(days=1)
    while not working_day(previous):
        previous -= timedelta(days=1)
    start = datetime.combine(previous, opening, KST)
    yield "supplies", "준비물", start
    yield "eve", "전날 안내", max(start, datetime.combine(previous, closing, KST) - timedelta(hours=2))
    yield "event", "당일 일정", datetime.combine(day, opening, KST)


def reminders(events, teachers, now, *, lookup, connection=None, checks=()):
    """올린 자료의 일정마다 교사 확인만 예약한다. 보호자 안내는 사람이 결정한다. 날짜가 엇갈린 행사는 고른 뒤에 알린다."""
    open_checks, groups, first = disputed(events, checks), {}, {}
    for e in events:
        if series := e["evidence"].get("series"):
            first[series] = min(first.get(series, e["date"]), e["date"])
    for e in sorted(events, key=lambda e: (e["status"] != "confirmed", bool(e["classroom_ids"]), str(e["document_id"]))):
        # 매주 하는 일은 처음 시작하는 날에만 알려요
        if e["source"] == "uploaded" and e["date"] >= now.date() and e["id"] not in open_checks and (
                first.get(e["evidence"].get("series"), e["date"]) == e["date"]):
            groups.setdefault((e["occasion"], e["date"], e["end_date"]), []).append(e)

    quiet_hours = cache(lookup)
    result = {}
    for teacher in teachers:
        uid = teacher["id"]
        rooms = {str(c["id"]) for c in teacher["classrooms"]}
        for rows in groups.values():
            event = next((e for e in rows if not e["classroom_ids"] or rooms.intersection(map(str, e["classroom_ids"]))), None)
            if event is None:
                continue
            day, title = event["date"], event["title"]
            audience = ",".join(sorted(map(str, event["classroom_ids"]))) or "all"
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


# 옛 행사 점검과 시험판(agents/compare)만 써요. 행사 점검을 걷어 낼 때 같이 지워요.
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
