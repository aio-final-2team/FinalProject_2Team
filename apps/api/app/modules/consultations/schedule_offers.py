"""일정 담당의 제안: 원 일정 옮기기·더하기·쉬는 날, 말한 사람의 바쁜 시간. 카드만 만들고 바꾸지 않아요."""

from datetime import datetime
from urllib.parse import urlencode

from agents.guardrails.sensitive import mask_sensitive
from app.core.action_cards import ORDER, Offers, card, clock, day, day_text, field, span_text, word
from app.core.calendar import CLOSED_DAY_ROLES
from app.core.schedule import KST

BUSY = {"class": "수업", "meeting": "회의", "duty": "당번", "off": "쉬는 날", "other": "기타"}  # 화면 BUSY_LABEL과 같아요
MAX_LISTED = 80
ONLY_DIRECTOR = "쉬는 날은 원장님만 정할 수 있어요."
NO_DOCUMENT = "이 일정이 적힌 자료가 없어서 넣을 수 없어요. 통신문을 먼저 올려 주세요."
NO_EVENT = "원 일정에서 그 일정을 찾지 못했어요. 일정 이름이나 지금 날짜를 알려 주세요."
WHOLE_ONLY = "쉬는 날은 원 전체 자료로만 정할 수 있어요."
REFS = "그 말이 가리킬 수 있는 일정의 ref를 모두 적은 목록. 하나로 정해지면 하나만, 이름이 같은 일정이 여럿인데 어느 것인지 말하지 않았으면 전부 적는다. 없으면 빈 목록"
DAY = "YYYY-MM-DD. 말하지 않았으면 빈 글"
END = "여러 날일 때만 끝나는 날 YYYY-MM-DD. 말하지 않았으면 빈 글"


class ScheduleOffers(Offers):
    """events(from, to)는 이 사람이 보는 원 일정(확인한 것과 확인 전 후보), class_docs는 특정 반에만 나간 자료 id예요."""

    def __init__(self, today, role, events, sources, class_docs=()):
        super().__init__(today)
        self.role, self.events, self.sources, self.class_docs = role, events, sources, set(class_docs)
        self.looked, self.listed = False, {}  # 목록을 봤는지, ref → 원 일정
        self.tools = {"school_events": self.school_events, "move_event": self.move_event, "add_event": self.add_event,
                      "set_closed_day": self.set_closed_day, "add_busy": self.add_busy}

    def specs(self):
        return [
            {"name": "school_events",
             "description": "바꿀 원 일정을 고르려고 목록과 ref를 봐요. confirmed가 false면 자료에만 있고 아직 확인하지 않은 일정이에요. "
                            "선생님이 일정을 바꿔 달라고 할 때만 쓴다. 일정이 언제인지 묻는 말에는 쓰지 않고 documents나 open_task를 쓴다.",
             "args": {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD. 지난 일정도 바꿀 수 있으니 넉넉히 잡는다. 1년까지"}},
            {"name": "move_event",
             "description": ORDER + "이미 있는 원 일정의 날짜를 바꾼다. school_events로 ref를 본 다음 차례에 부른다.",
             "args": {"refs": REFS, "date": "새 날짜 " + DAY, "end_date": END}},
            {"name": "add_event",
             "description": ORDER + "원 일정에 없는 일정을 새로 넣는다. 그 일정이 적힌 자료를 documents로 찾은 다음 차례에 부른다. 쉬는 날은 set_closed_day를 쓴다.",
             "args": {"ref": "그 일정이 적힌 자료 조각의 ref. 없으면 빈 글", "title": "일정 이름만 짧게", "date": DAY, "end_date": END}},
            {"name": "set_closed_day",
             "description": ORDER + "원 전체가 쉬는 날(휴원·방학)을 정하거나 없앤다. 선생님 한 사람이 쉬는 것은 add_busy다. "
                            "school_events나 documents로 ref를 본 다음 차례에 부른다.",
             "args": {"refs": "일정이나 자료 조각. " + REFS, "title": "자료 조각으로 새로 정할 때만 이름", "date": DAY, "end_date": END,
                      "cancel": "쉬는 날을 없애 달라는 말이면 yes, 아니면 빈 글"}},
            {"name": "add_busy",
             "description": ORDER + "말한 사람 본인이 상담을 못 받는 바쁜 시간을 넣는다. 원 행사나 아이 일에는 쓰지 않는다.",
             "args": {"date": DAY, "start": "시작 HH:MM(24시간). 말하지 않았으면 빈 글", "end": "끝 HH:MM(24시간). 말하지 않았으면 빈 글",
                      "kind": "; ".join(f"{key}={label}" for key, label in BUSY.items()) + ". 말하지 않았으면 other"}},
        ]

    def school_events(self, args):
        start, end = day(args, "from"), day(args, "to")
        if start is None or end is None or not 0 <= (end - start).days <= 366:
            raise ValueError("from부터 to까지 1년 안의 날짜를 적어요")
        rows = self.events(start, end)
        if len(rows) > MAX_LISTED:
            raise ValueError("일정이 너무 많아요. 기간을 줄여요")
        self.looked = True
        refs = {self._key(event): ref for ref, event in self.listed.items()}
        listing = []
        for event in rows:
            ref = refs.setdefault(self._key(event), f"e{len(refs) + 1}")
            self.listed[ref] = event
            listing.append({"ref": ref, "title": mask_sensitive(event["title"]), "date": str(event["date"]),
                            "end_date": event["end_date"] and str(event["end_date"]), "closed": event["closed"],
                            "confirmed": event["confirmed"], "document_title": mask_sensitive(event["document_title"])})
        return {"listing": listing}

    @staticmethod
    def _key(event):
        return event["event_id"] or (event["document_id"], event["date"], event["end_date"], event["title"])

    def _refs(self, args, known, needed):
        refs = args["refs"] or []
        refs = [refs] if isinstance(refs, str) else refs
        if not self.seen & needed:
            raise ValueError(f"{'나 '.join(sorted(needed))}로 먼저 찾아보고, 다음 차례에 불러요")
        if not isinstance(refs, list) or any(ref not in known or ref not in self.seen for ref in refs):
            raise ValueError("refs는 앞 차례 found에 나온 ref만 적어요")
        return list(dict.fromkeys(refs))

    def _which(self, refs):
        rows = [f"· {e['title']} {span_text(e['date'], e['end_date'], self.today)}" for e in map(self.listed.get, refs) if e]
        return self.ask("\n".join(["어느 일정인가요?", *rows]))

    def move_event(self, args):
        refs = self._refs(args, self.listed, {"school_events"})
        if len(refs) != 1:
            return self._which(refs) if refs else self.ask(NO_EVENT)
        event, start, end = self.listed[refs[0]], day(args, "date"), day(args, "end_date")
        if event["closed"] and self.role not in CLOSED_DAY_ROLES:
            return self.ask(ONLY_DIRECTOR)
        if not (start or end):
            return self.ask(f"‘{event['title']}’ 날짜를 몇 월 며칠로 바꿀까요?")
        return self._change(event, start, end, event["closed"])

    def _change(self, event, start, end, closed):
        """지금 일정에서 날짜·쉬는 날만 바꾼 카드예요. 끝날을 말하지 않으면 원래 길이를 지켜요."""
        old, old_end, today = event["date"], event["end_date"], self.today
        start = start or old
        end = self._end(start, end or (old_end and start + (old_end - old)))

        def shown(first, last, off):
            row = field("date", "날짜", span_text(first, last, today), f"{first}~{last or first}")
            return [row, field("closed", "쉬는 날", "쉬는 날" if off else "쉬는 날 아님", off)] if closed or event["closed"] else [row]

        body = {"document_id": str(event["document_id"]), "title": event["title"], "date": str(start),
                "end_date": end and str(end), "closed": closed}
        if not event["confirmed"]:
            note = (f"자료에는 {span_text(old, old_end, today)}로 적혀 있어요. 그 날짜는 확인 안 한 채로 남아요."
                    if (start, end) != (old, old_end) else self._from(event["document_title"]))
            return self.add(card("event_closed" if closed else "event_add", f"{event['title']} 넣기", None, shown(start, end, closed),
                                 "POST", "/calendar/events", body, note))
        if (start, end, closed) == (old, old_end, event["closed"]):
            return self.ask(f"‘{event['title']}’ 일정은 이미 {span_text(old, old_end, today)}이에요.")
        if start != old and self._already(event["title"], start):
            return self.ask(f"‘{event['title']}’ 일정은 {day_text(start, today)}에 이미 하나 있어요. 원 일정에서 확인해 주세요.")
        body["replaces"] = {"event_id": str(event["event_id"]), "date": str(old), "end_date": old_end and str(old_end),
                            "closed": event["closed"]}
        turned = closed != event["closed"]
        return self.add(card("event_closed" if turned else "event_move",
                             f"{event['title']} " + ("쉬는 날로 정하기" if turned else "날짜 바꾸기"),
                             shown(old, old_end, event["closed"]), shown(start, end, closed),
                             "POST", "/calendar/events", body, self._from(event["document_title"])))

    def _already(self, title, start):
        return [e for e in self.events(start, start) if e["confirmed"] and e["date"] == start
                and "".join(e["title"].split()) == "".join(title.split())]

    @staticmethod
    def _end(start, end):
        if end is not None and end < start:
            raise ValueError("end_date가 date보다 빨라요")
        return None if end == start else end

    @staticmethod
    def _from(title):
        return f"‘{title}’에 있는 일정이에요."

    def add_event(self, args):
        return self._new(args, word(args, "ref"), False)

    def _new(self, args, ref, closed):
        title, start, end = word(args, "title"), day(args, "date"), day(args, "end_date")
        if not title:
            return self.ask("어떤 일정을 넣을까요?")
        if start is None:
            return self.ask(f"‘{title}’ 날짜는 몇 월 며칠인가요?")
        if not ref:
            if "documents" not in self.seen:
                raise ValueError("documents로 이 일정이 적힌 자료를 먼저 찾고, 다음 차례에 불러요")
            return self.ask(NO_DOCUMENT)
        source = self.sources.get(self.found.get(ref, {}).get("chunk_id"))
        if source is None or ref not in self.seen:
            raise ValueError("ref는 앞 차례 found에 나온 자료 조각의 ref예요")
        if closed and source["document_id"] in self.class_docs:
            return self.ask(WHOLE_ONLY)
        end = self._end(start, end)
        same = self._already(title, start)
        if same:
            return self._change(same[0], start, end, True) if closed else self.ask(
                f"‘{title}’ 일정은 이미 {day_text(start, self.today)}에 있어요.")
        event = {"title": title, "date": start, "end_date": end, "closed": False, "confirmed": False, "event_id": None,
                 "document_id": source["document_id"], "document_title": source["title"]}
        return self._change(event, start, end, closed)

    def set_closed_day(self, args):
        if self.role not in CLOSED_DAY_ROLES:
            return self.ask(ONLY_DIRECTOR)
        cancel = str(args["cancel"]).lower() in ("yes", "true")
        refs = self._refs(args, self.listed if cancel else {**self.listed, **self.found},
                          {"school_events"} if cancel else {"school_events", "documents"})
        events = [ref for ref in refs if ref in self.listed]
        if len(events) > 1:
            return self._which(events)
        if not events:
            return self.ask(NO_EVENT) if cancel else self._new(args, refs[0] if refs else "", True)
        event = self.listed[events[0]]
        if not cancel:
            if event["document_id"] in self.class_docs:
                return self.ask(WHOLE_ONLY)
            return self._change(event, day(args, "date"), day(args, "end_date"), True)
        when = span_text(event["date"], event["end_date"], self.today)
        if not event["closed"]:
            return self.ask(f"‘{event['title']}’ {when}은 지금 쉬는 날이 아니에요.")
        query = {"if_date": event["date"], **({"if_end_date": event["end_date"]} if event["end_date"] else {}), "if_closed": "true"}
        return self.add(card("event_closed", f"{event['title']} 쉬는 날 없애기",
                             [field("date", "날짜", when, f"{event['date']}~{event['end_date'] or event['date']}")],
                             [field("date", "날짜", "원 일정에서 빠져요", "")],
                             "DELETE", f"/calendar/events/{event['event_id']}?{urlencode(query)}"))

    def add_busy(self, args):
        on, start, end, kind = day(args, "date"), clock(args, "start"), clock(args, "end"), args["kind"] or "other"
        if kind not in BUSY:
            raise ValueError(f"kind는 {'|'.join(BUSY)} 중 하나예요")
        if on is None:
            return self.ask("며칠의 바쁜 시간인가요?")
        if start is None or end is None:
            return self.ask("몇 시부터 몇 시까지인가요?")
        if start >= end:
            raise ValueError("start는 end보다 빨라야 해요")
        body = {"start_at": datetime.combine(on, start, KST).isoformat(), "end_at": datetime.combine(on, end, KST).isoformat(),
                "kind": kind, "once": True}
        return self.add(card("busy_add", "내 바쁜 시간 넣기", None, [
            field("date", "날짜", day_text(on, self.today), on), field("time", "시간", f"{start:%H:%M}~{end:%H:%M}", f"{start:%H:%M}~{end:%H:%M}"),
            field("kind", "종류", BUSY[kind], kind)], "POST", "/staff/busy-blocks", body, "이 시간에는 상담이 잡히지 않아요."))
