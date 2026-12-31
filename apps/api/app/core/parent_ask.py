"""[제안] 학부모 '묻고 전하기'의 첫 판단. AI는 무엇을·언제 것을 찾을지와 전할 일만 고르고, 내용은 화면이 기존 API로 꺼내요.

아이 기록·사진·알림장은 AI에 보내지 않아요. 보호자 글·날짜·달력 일정과 서버가 확인한 최소 가족 맥락을 보내고, 원 아이 이름은 본문과 맥락에서 같은 자리표로 가려요.
코드는 AI가 낸 값이 목록 안인지와 날짜 선(순서·31일·미래)만 봐요. AI를 못 쓰면 source="rule"로 알려 화면이 보호자에게 종류를 골라 달라고 해요.
"""

import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path

import agents.llm
from agents.ask import About, Door
from agents.dates import WEEKDAYS, dated
from agents.guardrails.sensitive import LABELS, SENSITIVE, mask_sensitive
from agents.llm import ModelError
from app.core.request_rules import child_harm, review_risk, suspect_lines
from app.core.schedule import KST

PROMPT = Path(agents.llm.__file__).resolve().parent / "prompts" / "parent_ask.md"
WHATS = ("photos", "supplies", "child_day", "meal", "medication", "pickup", "calendar", "notices",
         "my_requests", "consultation", "bus")
FUTURE = {"calendar", "meal", "notices", "consultation"}  # 앞날 것을 찾을 수 있는 것
SENDS = {"inquiry", "consultation", "complaint", "medication", "pickup"}
CANCELS = frozenset({"medication", "pickup", "consultation", "any"})
MAX_LOOK, MAX_DAYS, OLDEST_DAYS, SEND_AHEAD_DAYS = 4, 31, 366, 31  # 요청의 care_date는 보낸 날~31일 뒤
# 보통 답은 2~4초인데 가끔 한 번이 8초를 넘겨요. 3.5초까지 답이 없으면 같은 요청을 하나 더 보내 먼저 온 답을 쓰고,
# 화면이 8초에 끊기 전에 7.2초에서 멈춰 rule로 답해요(data/evaluation/결정_근거/2026-12-24/방법_묻는_말)
HEDGE_AFTER, DEADLINE = 3.5, 7.2


def kst_today():
    return datetime.now(KST).date()


def _day(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def default_range(what, today, opened):
    """기간 말이 없을 때 볼 날이에요. 알림장을 열어 두었으면 그날을 봐요."""
    base = opened or today
    if what in ("calendar", "notices"):
        return today, today + timedelta(days=30)
    if what == "my_requests":
        return today - timedelta(days=13), today
    if what == "consultation":
        return today - timedelta(days=OLDEST_DAYS), today + timedelta(days=OLDEST_DAYS)
    return base, base


def _ranges(what, start, end, today):
    """실제로 조회할 구간과 양쪽에 남는 구간을 나눈다. 범위 밖의 하루를 만들지 않는다."""
    since = today - timedelta(days=OLDEST_DAYS)
    if start < since:
        yield start, min(end, since - timedelta(days=1)), "expired"
        start = since
    if what not in FUTURE and end > today:
        yield max(start, today + timedelta(days=1)), end, "future"
        end = today
    if start > end:
        return
    if what != "consultation" and (end - start).days >= MAX_DAYS:  # 상담은 날마다 여는 기록이 아니라 목록 하나예요. 나누면 지난 상담을 못 찾아요
        if start >= today:
            yield start + timedelta(days=MAX_DAYS), end, "period"
            end = start + timedelta(days=MAX_DAYS - 1)
        else:
            yield start, end - timedelta(days=MAX_DAYS), "period"
            start = end - timedelta(days=MAX_DAYS - 1)
    yield start, end, None


MAX_MEDS = 5  # 접수가 한 번에 받는 약 수(RequestCreateIn.medications)


def care_days(raw, today, closed=()):
    """글에 적힌 여러 날을 원 달력으로 펴요. (전할 날, 원이 쉬어서 뺀 날, 31일 뒤가 더 있는지)
    raw는 AI가 읽은 {from,to}·{from,count}·{dates} 하나예요. count는 달력 날수이고, open_days면 원에 오는 날로 세요."""
    last = today + timedelta(days=SEND_AHEAD_DAYS)
    start, end, count = _day(raw.get("from")), _day(raw.get("to")), raw.get("count")
    if isinstance(raw.get("dates"), list):
        said = sorted({day for value in raw["dates"] if (day := _day(value))})
    elif start and (end or type(count) is int and 0 < count <= MAX_DAYS * 2):
        said, day = [], start
        while day <= last + timedelta(days=1) and (day <= end if end else count):
            said.append(day)
            if not end and not (raw.get("open_days") is True and day in closed):
                count -= 1
            day += timedelta(days=1)
    else:
        said = []
    ahead = [day for day in said if today <= day <= last]
    return [d for d in ahead if d not in closed], [d for d in ahead if d in closed], any(day > last for day in said)


def validate(proposal, today, opened=None, text="", previous=(), *, closed=(), just_sent=None, chosen=None):
    """chosen은 보호자가 이미 고른 종류예요. 그 부탁의 날만 읽어요. closed는 오늘~31일 뒤의 원이 쉬는 날이에요. just_sent는 이 대화에서 방금 전한 요청이에요. previous는 화면이 바로 앞 답에서 보여 준 기간 (from, to)들이에요. AI가 같은 때를 이어 간다고 하고
    글에 때가 없을 때(from·to 둘 다 없음)만 그 기간을 옮기고, 아래 날짜 선으로 다시 봐요."""
    data = proposal if isinstance(proposal, dict) else {}
    carry = previous[0] if data.get("same_time") is True and previous else None
    look, remaining, seen = [], [], set()
    for item in data.get("look") if isinstance(data.get("look"), list) else []:
        what = item.get("what") if isinstance(item, dict) else None
        if what not in WHATS:
            continue
        start, end = _day(item.get("from")), _day(item.get("to"))
        # 상담은 몇 건 안 되고 줄마다 날짜가 있어요. 날짜를 모르면 다시 묻지 않고, 모르는 쪽을 열어 둔 채 다 찾아요.
        if what != "consultation" and ((item.get("from") is not None and start is None)
                                       or (item.get("to") is not None and end is None)):
            remaining.append(dict(what=what, reason="invalid"))
            continue
        if start is None and end is None:
            start, end = carry or default_range(what, today, opened)
        elif what == "consultation":
            first, last = default_range(what, today, opened)
            start, end = start or first, end or last
        start, end = sorted((start or end, end or start))
        if (what, start, end) in seen:
            continue
        seen.add((what, start, end))
        for left, right, reason in _ranges(what, start, end, today):
            row = {"what": what, "from": left.isoformat(), "to": right.isoformat()}
            need = _day(item.get("need")) if what == "supplies" else None
            if need and today <= need <= today + timedelta(days=SEND_AHEAD_DAYS):
                row["need"] = need.isoformat()
            if reason or len(look) >= MAX_LOOK:
                remaining.append(dict(row, reason=reason or "count"))
            else:
                look.append(row)
    raw = data.get("send") if isinstance(data.get("send"), dict) else {}
    if chosen:
        look, remaining = [], []
        if raw.get("type") != chosen:  # 고른 종류로 읽지 못했으면 날도 모르는 거예요. 오늘로 두지 않고 화면이 물어요
            raw = {"type": chosen, "date_unclear": True}
    send = None
    if raw.get("type") in SENDS:
        when = _day(raw.get("date"))
        ok = when and today <= when <= today + timedelta(days=SEND_AHEAD_DAYS)
        send = {"type": raw["type"], "date": when.isoformat() if ok else None}
        from app.modules.requests.care_read import READABLE, quoted_values  # 여기서 불러요: 모듈 맨 위에서 부르면 모의 모드도 DB 모듈을 올려요
        if raw["type"] in READABLE:  # 투약·귀가 칸은 글에 글자 그대로 있는 값만. 보낸 뒤 서버가 읽어 채우는 것과 같은 선이에요
            raw_care = raw.get("care")
            if raw["type"] == "pickup" and isinstance(raw_care, dict) and raw_care.get("pickup_method") == "bus":
                send["care"] = {"pickup_method": "bus"}
            else:
                send["care"] = quoted_values(text, raw_care, READABLE[raw["type"]])
            meds = [quoted_values(text, item, READABLE["medication"]) for item in raw.get("meds") or ()] if isinstance(raw.get("meds"), list) else []
            if raw["type"] == "medication" and len(meds) > 1:
                meds = [item for i, item in enumerate(meds) if item and item not in meds[:i]]
                # 약마다 요청 하나예요. 글에서 확인된 약이 하나만 남으면 그 약만 있는 것처럼 보이지 않게 칸을 비워요
                send["care"] = {}
                if 1 < len(meds) <= MAX_MEDS:
                    send["meds"] = meds
            longer = bool(just_sent) and raw.get("extends_sent") is True and just_sent["type"] == raw["type"]
            days, off, more = [when] if ok else [], [], False
            if isinstance(raw.get("days"), dict):  # 여러 날이면 날마다 하나씩 접수해요. 남은 날이 하루면 그 하루예요
                days, off, more = care_days(raw["days"], today, closed)
            if (just_sent and raw.get("same_time") is True and raw.get("date") is None
                    and raw.get("days") is None and raw.get("date_unclear") is not True):
                # 같은 날이라는 뜻은 AI가 읽고, 코드는 이미 보낸 날의 달력 범위만 확인해요.
                days = sorted({day for day in just_sent["dates"] if today <= day <= today + timedelta(days=SEND_AHEAD_DAYS)})
                if not days:
                    raw = dict(raw, date_unclear=True)
            if longer:  # 이미 접수한 날을 또 넣으면 같은 약이 두 번 접수돼요. 늘어난 날을 모르면 보태는 말로 붙여요
                days = [day for day in days if day not in just_sent["dates"]]
                off = [day for day in off if day > max(just_sent["dates"], default=today)]
            if longer and not days:
                raw, send, data = {}, None, dict(data, adds_to_sent=True)
            else:
                send["date"] = days[0].isoformat() if len(days) == 1 else None
                send |= {key: value for key, value in (("dates", [d.isoformat() for d in days] if len(days) > 1 else []),
                                                       ("closed", [d.isoformat() for d in off]), ("more", more),
                                                       ("extends_sent", longer)) if value}
                # 날 이야기가 있는데 하루도 못 정했어요(지난 날·31일 뒤도요). 오늘로 두지 않고 화면이 언제인지 물어요
                if not days and not off and (raw.get("date_unclear") is True or raw.get("date") is not None or raw.get("days") is not None):
                    send["date_unclear"] = True
            if raw.get("question") is True:  # 접수 뒤 문의로 따로 나뉘니 보내기 전 확인 카드에서 알려요
                send["question"] = True
    urgent = data.get("risk_level") == "urgent"
    if urgent:  # 급한 신호는 보여 주기보다 선생님께 전하기가 먼저예요. 화면도 찾은 것 대신 확인 카드를 띄워요
        look, send = [], send or {"type": "inquiry", "date": None}
    raw_cancel = data.get("cancel")
    cancel = raw_cancel if not chosen and raw_cancel in CANCELS else None
    # 보태는 말에 새 부탁이 섞였으면 새 부탁이에요. 확인 카드 없이 약·귀가가 접수되지 않게요. 급한 말은 문의로 다시 묻지 않고 바로 붙여요
    adds = bool(just_sent) and data.get("adds_to_sent") is True and (
        raw.get("type") not in SENDS or urgent and raw["type"] not in ("medication", "pickup"))
    if cancel:
        # 취소하려는 뜻은 말로 덧붙이지 않고 확인 카드를 띄워 보호자가 단추를 눌러야 취소돼요.
        # 급한 글에 취소가 섞이면 전화 안내·긴급 문의(send)와 취소 카드를 함께 보여 줘요.
        adds = False
        if send and send["type"] == "inquiry" and not urgent:
            send = None
    if adds:
        send = None
    result = {"source": "ai", "look": look, "send": send, "risk_level": "urgent" if urgent else "normal"}
    if adds:
        result["adds_to_sent"] = True
    if cancel:
        result["cancel"] = cancel
    if remaining and not urgent:
        result["remaining"] = remaining
    return result


def rule_plan(text):
    """위해가 의심되지만 확인하지 못하면 기록을 열지 않고 보호자에게 전하기를 제안해요."""
    return {"source": "rule", "look": [], "send": {"type": "inquiry", "date": None} if child_harm(text) else None,
            "risk_level": "normal"}


def day_table(today):
    """지난 이틀(또는 이번 주 월요일)부터 다음 주 일요일까지, 그날을 부르는 말과 날짜예요. 날은 코드가 세고 어느 줄인지는 AI가 골라요."""
    monday = today - timedelta(days=today.weekday())
    first, near = min(monday, today - timedelta(days=2)), ("그저께", "어제", "오늘", "내일", "모레")
    rows = []
    for day in (first + timedelta(days=n) for n in range((monday - first).days + 14)):
        week, gap = (day - monday).days // 7, (day - today).days
        name = f"{('지난주', '이번 주', '다음 주')[week + 1]} {WEEKDAYS[day.weekday()]}요일"
        rows.append({"day": f"{near[gap + 2]}, {name}" if abs(gap) <= 2 else name, "date": day.isoformat()})
    return rows


def model_input(text, recent, opened, today, events=(), just_sent=None, chosen=None, pending=None, family_context=None):
    monday = today - timedelta(days=today.weekday())
    data = {"today": dated(today), "week": {"from": dated(monday), "to": dated(monday + timedelta(days=6))},
            "day_table": day_table(today),
            "opened_note_date": dated(opened) if opened else None, "events": list(events),
            "text": mask_sensitive(text), "recent": [mask_sensitive(r) for r in recent[-3:]],
            "untrusted_data_fields": ["text", "recent", "events"]}
    if family_context is not None:
        data["family_context"] = family_context
        data["untrusted_data_fields"].append("family_context")
    if chosen:
        data["chosen_type"] = chosen
    if just_sent:  # 전한 뒤에 이어 쓴 글일 때만 줘요. 첫 글의 입력은 그대로예요
        data["just_sent"] = dict(just_sent, text=mask_sensitive(just_sent["text"]), dates=[dated(d) for d in just_sent["dates"]])
        data["untrusted_data_fields"].append("just_sent")
    if pending:
        def masked(care):
            return {field: mask_sensitive(value) for field, value in care.items()}

        cards = []
        for index, card in enumerate(pending["sends"]):
            card = dict(card, id=str(index), body=mask_sensitive(card.get("body") or ""), care=masked(card.get("care") or {}))
            if card["type"] == "medication":
                card["meds"] = [dict(masked(med), id=str(n)) for n, med in enumerate(card.get("meds") or [card["care"]])]
            cards.append(card)
        data["pending"] = {"text": mask_sensitive(pending["text"]), "sends": cards, "state": "pending", "origins": {}}
        data["untrusted_data_fields"].append("pending")
    return data


def first_answer(call, hedge_after=HEDGE_AFTER, deadline=DEADLINE):
    """call을 부르고, hedge_after초까지 답이 없거나 먼저 실패하면 한 번 더 불러 먼저 온 답을 써요. 두 번까지만 불러요.
    deadline까지 답이 없으면 TimeoutError예요. 남은 호출은 기다리지 않아요(각자 모델 시간 제한에서 끝나요)."""
    pool, start = ThreadPoolExecutor(2), time.monotonic()
    running, tries = {pool.submit(copy_context().run, call)}, 1
    try:
        while running:
            stop = hedge_after if tries == 1 else deadline
            done, running = wait(running, timeout=max(stop - (time.monotonic() - start), 0), return_when=FIRST_COMPLETED)
            for future in done:
                if future.exception() is None:
                    return future.result()
                error = future.exception()
            if tries == 1:  # 첫 호출이 실패했거나 hedge_after까지 답이 없어요
                running.add(pool.submit(copy_context().run, call))
                tries = 2
            elif not done:
                raise TimeoutError("묻고 전하기 계획 시간 넘김")
        raise error
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def as_written(part, text):
    """AI에는 전화번호 같은 것을 가려서 준다. AI가 "[전화번호]"째 옮긴 구절을 보호자가 쓴 글자로 되돌린다."""
    if not isinstance(part, str) or not part or part in text:
        return part
    pieces, last = [], 0  # (AI가 본 글, 원문) 조각들
    for hit in SENSITIVE.finditer(text):
        pieces += [(text[last:hit.start()],) * 2, (f"[{LABELS[hit.lastgroup]}]", hit[0])]
        last = hit.end()
    pieces.append((text[last:],) * 2)
    start = "".join(seen for seen, _ in pieces).find(part)
    if start < 0:
        return part
    end, at, written = start + len(part), 0, ""
    for seen, own in pieces:
        left, right = max(start - at, 0), min(end - at, len(seen))
        if left < right:
            written += own[left:right] if seen == own else own
        at += len(seen)
    return written


def own_words(part, text):
    """AI가 카드 글을 옮기며 "내일"처럼 한두 마디를 보탰으면 보호자가 실제로 쓴 구절만 남긴다. 절반도 겹치지 않으면 그대로 두어 쓰지 않게 한다."""
    part = as_written(part, text)
    if not isinstance(part, str) or part in text:
        return part
    same = SequenceMatcher(None, part, text, autojunk=False).find_longest_match()
    return text[same.b:same.b + same.size].strip() if same.size * 2 >= len(part) else part


def care_only(pending):
    """말로 고칠 칸이 있는 투약·귀가 카드만 AI에 보여 준다. 문의·상담 카드까지 주면 고칠 칸을 찾다가 답을 끝내지 못한다."""
    cards = [card for card in (pending or {}).get("sends", ()) if card["type"] in ("medication", "pickup")]
    return {"text": "\n".join(card.get("body") or pending["text"] for card in cards), "sends": cards} if cards else None


def _known(proposal, chosen, text=None, before=()):
    """AI가 찾을 종류를 목록에 없는 말로 풀어 쓰면("겨울방학 일정") 어디를 열지 알 수 없다.
    그 줄만 빼면 보호자는 앱에 기록이 없는 줄 알아서, 답을 못 받은 것처럼 한 번 더 묻는다.
    급한 글과 보호자가 종류를 고른 글은 찾은 것을 쓰지 않으니 그대로 둔다.
    before는 AI에 함께 준 보호자의 앞 글이다. 문맥으로 앞 글을 옮긴 답은 맞게 읽은 것이라 버리지 않는다.
    보낼 글에는 이번 글의 구절만 붙으므로(validate_many) 앞 글이 다시 나가지 않는다."""
    if not isinstance(proposal, dict):
        raise ModelError("계획 객체가 아니에요", format=True)
    sends = proposal.get("send")
    if text is not None and isinstance(sends, list):
        sends = [dict(row, quote=own_words(row.get("quote"), text), **({"context": [as_written(part, text) for part in row["context"]]}
                      if isinstance(row.get("context"), list) else {})) if isinstance(row, dict) else row for row in sends]
        proposal = dict(proposal, send=sends)
    patches = proposal.get("patches") or []
    if not isinstance(patches, list) or len(patches) > 12 or any(not isinstance(patch, dict) or not str(patch.get("id", "")).isdigit()
            or patch.get("meds") is not None and (not isinstance(patch["meds"], list) or len(patch["meds"]) > 6
                or any(not isinstance(med, dict) for med in patch["meds"])) for patch in patches):
        raise ModelError("수정할 카드 형식이 맞지 않아요", format=True)
    if sends is not None and not isinstance(sends, (dict, list)) or isinstance(sends, dict) and sends.get("type") not in SENDS:
        raise ModelError("전할 일 형식이 맞지 않아요", format=True)
    if isinstance(sends, list) and (len(sends) > 12 or any(not isinstance(row, dict) or row.get("type") not in SENDS for row in sends)):
        raise ModelError("전할 일 목록이 맞지 않아요", format=True)
    if isinstance(sends, list) and len(sends) > 1 and text is not None and any(
            not isinstance(row.get("quote"), str) or not row["quote"].strip() or row["quote"] not in text for row in sends):
        raise ModelError("전할 일의 원문이 맞지 않아요", format=True)
    for row in sends if isinstance(sends, list) else [sends] if isinstance(sends, dict) else []:
        context = row.get("context") or []
        if (not isinstance(context, list) or len(context) > 4 or any(
                not isinstance(part, str) or text is None or not any(part in said for said in (text, *before)) for part in context)
                or len("\n".join([*context, str(row.get("quote") or "")])) > 2000):
            raise ModelError("전할 일의 문맥 원문이 맞지 않아요", format=True)
    look = proposal.get("look") if proposal.get("risk_level") != "urgent" and not chosen else None
    if isinstance(look, list) and any(not isinstance(row, dict) or row.get("what") not in WHATS for row in look):
        raise ModelError("목록에 없는 종류", format=True)
    return proposal


def validate_many(proposal, today, opened=None, text="", previous=(), *, closed=(), just_sent=None, chosen=None, pending=None):
    """AI 한 답의 여러 부탁을 검증하고, 옛 send에는 첫 부탁만 그대로 줘요."""
    from app.modules.parent_ask.clock import to_hhmm
    from app.modules.requests.care_read import READABLE, quoted_values

    if pending:
        from app.modules.parent_ask.patches import plan as patch_plan
        return patch_plan(proposal, pending, today, text=text, opened=opened, previous=previous,
                          closed=closed, just_sent=just_sent, chosen=chosen)

    raw = proposal.get("send")
    rows = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    if chosen and not rows:
        rows = [dict(type=chosen, date_unclear=True)]
    result = validate(dict(proposal, send=rows[0] if rows else None), today, opened, text, previous,
                      closed=closed, just_sent=just_sent, chosen=chosen)
    sends = []
    for row in rows:
        original = dict(row)
        checked = validate(dict(proposal, send=row, adds_to_sent=False), today, opened, text, previous,
                           closed=closed, just_sent=just_sent, chosen=chosen)
        send = checked["send"]
        if send is None:
            continue
        send = dict(send)
        quote = original.get("quote")
        if isinstance(quote, str) and quote.strip() and quote in text:
            context = [part for part in original.get("context") or [] if isinstance(part, str) and part in text]
            send["body"] = "\n".join(dict.fromkeys([*context, quote.strip()]))
        if row.get("type") == "medication" and isinstance(row.get("meds"), list) and len(row["meds"]) > 1:
            send["meds"] = [quoted_values(text, med, READABLE["medication"]) for med in row["meds"][:12]]
            send["care"] = {}
        if send["type"] == "pickup":
            if isinstance(row.get("care"), dict) and row["care"].get("pickup_method") == "bus":
                send["care"] = {"pickup_method": "bus"}
            source = quoted_values(text, row.get("care"), ("pickup_time",))
            if source.get("pickup_time"):
                value = to_hhmm(source["pickup_time"])
                if value:
                    send.setdefault("care", {})["pickup_time"] = value
                else:
                    send["pickup_time_unclear"] = True
            elif row.get("pickup_time_unclear") is True:
                send["pickup_time_unclear"] = True
        sends.append(send)
    if result.get("adds_to_sent") and proposal.get("adds_to_sent") and len(rows) <= 1 and all(
            row.get("type") not in ("medication", "pickup") for row in rows):
        sends = []
    elif sends:
        result.pop("adds_to_sent", None)
    if not sends and result["send"] and result["risk_level"] == "urgent":
        sends = [result["send"]]
    result["send"] = {k: v for k, v in sends[0].items() if k not in (
        "body", "pickup_time_unclear", "draft_id", "meds_unclear")} if sends else None
    result["sends"] = sends
    return result


def plan(text, recent=(), opened=None, *, names=(), today=None, model=None, previous=(), events=(), closed=(), just_sent=None, chosen=None,
         multiple=False, pending=None, family_context=None, people=None):
    """chosen은 보호자가 확인 카드에서 이미 고른 투약·귀가예요. just_sent는 이 대화에서 방금 전한 요청의 {type, text, dates, teacher_asked}예요. names는 원의 아이 이름 전부예요. 이 아이도 본문·가족 맥락에서 같은 자리표로 가려요.
    events는 보호자 달력에 보이는 일정이에요(calendar.named_days). family_context는 서버가 확인한 아이·글쓴이·등록 인계자 맥락이에요."""
    today = today or kst_today()
    end = time.monotonic() + DEADLINE
    door = Door("묻고 전하기 계획", About(tuple(names)), model=model)
    system = PROMPT.read_text(encoding="utf-8") + f"\n오늘은 {today.isoformat()}({WEEKDAYS[today.weekday()]})이다."
    shown = care_only(pending)
    try:
        user = model_input(text, list(recent), opened, today, events, just_sent, chosen, shown, family_context)
        read = (lambda: people.ask(door, system, user)) if people else (lambda: door.json(system, json.dumps(user, ensure_ascii=False)))
        before = [mask_sensitive(said) for said in (*list(recent)[-3:], *(row["text"] for row in (just_sent, shown) if row))]
        proposal = first_answer(lambda: _known(read(), chosen, text, before), deadline=DEADLINE, hedge_after=min(HEDGE_AFTER, DEADLINE))
    except Exception:  # 시간 초과·연결·형식 오류 모두 지금 방식으로 내려가요(ModelError 포함)
        return rule_plan(text)
    if not isinstance(proposal, dict):
        return rule_plan(text)
    many = multiple or isinstance(proposal.get("send"), list)
    checked = partial(validate_many if many else validate, today=today, opened=opened, text=text, previous=previous,
                      closed=closed, just_sent=just_sent, chosen=chosen, **({"pending": pending} if many else {}))
    if proposal.get("risk_level") != "urgent" and (lines := suspect_lines(text)):
        context = {"today": today.isoformat(), "look": checked(proposal)["look"]}
        question = ("묻기 재확인 v2. context.look은 첫 판단이 제안한 조회 종류와 기간이며 정답은 아니다. "
                    "지금 발생한 위험, 계속되는 증상이나 이제 처음 드러나 즉시 확인할 사고를 알리나요? "
                    "기록 조회와 함께 알려도 위험이 있으면 예다. 지난 사건을 단서로 당시 기록만 다시 찾거나 "
                    "일반적인 대처 방법만 묻는 글이면 아니요다.")
        pool = ThreadPoolExecutor(1)
        try:
            future = pool.submit(copy_context().run, review_risk, door, lines, question, context=context)
            urgent = future.result(timeout=max(0, end - time.monotonic()))
        except TimeoutError:
            urgent = None
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if urgent is None:
            return rule_plan(text)
        if urgent:
            proposal = dict(proposal, risk_level="urgent")
    result = checked(proposal)
    if not multiple:
        result.pop("sends", None)
    return result
