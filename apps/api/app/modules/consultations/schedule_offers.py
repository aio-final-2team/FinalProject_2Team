"""일정 담당의 제안: 원 일정 옮기기·더하기·쉬는 날, 말한 사람의 바쁜 시간. 카드만 만들고 바꾸지 않아요."""

import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlencode

from agents.guardrails.sensitive import mask_sensitive
from app.core.action_cards import ORDER, Offers, card, clock, day, day_text, field, span_text, word
from app.core.calendar import CLOSED_DAY_ROLES, check_event_change
from app.core.errors import ApiError
from app.core.schedule import KST

BUSY = {"class": "수업", "meeting": "회의", "duty": "당번", "off": "쉬는 날", "other": "기타"}  # 화면 BUSY_LABEL과 같아요
MAX_LISTED = 80
BACK, AHEAD = timedelta(days=92), timedelta(days=366)  # 고를 일정은 지난 석 달부터 앞으로 한 해까지예요
ONLY_DIRECTOR = "쉬는 날은 원장님만 정할 수 있어요."
NO_DOCUMENT = "이 일정이 적힌 자료가 없어서 넣을 수 없어요. 통신문을 먼저 올려 주세요."
NO_EVENT = "원 일정에서 그 일정을 찾지 못했어요. 일정 이름이나 지금 날짜를 알려 주세요."
WHOLE_ONLY = "쉬는 날은 원 전체 자료로만 정할 수 있어요."
REFS = "그 말이 가리킬 수 있는 일정의 ref를 모두 적은 목록. 하나로 정해지면 하나만, 이름이 같은 일정이 여럿인데 어느 것인지 말하지 않았으면 전부 적는다. 없으면 빈 목록"
DAY = "YYYY-MM-DD. 말하지 않았으면 빈 글"
QUOTE = "그 자료에서 이 일정이 적힌 문장을 글자 그대로 옮긴 글. 앞부분(head)에 안 보이면 빈 글"
NAME = "보호자가 알아볼 짧은 일정 이름. 원문에 없는 사실은 더하지 않는다"
END = "여러 날일 때만 끝나는 날 YYYY-MM-DD. 말하지 않았으면 빈 글"


class ScheduleOffers(Offers):
    """events(from, to)는 이 사람이 보는 원 일정(확인한 것과 확인 전 후보), class_docs는 특정 반에만 나간 자료 id예요."""

    def __init__(self, today, role, question, events, sources, class_docs=()):
        super().__init__(today)
        self.numbers = Counter(map(int, re.findall(r"\d+", question)))  # 질문에 적힌 숫자. 고른 일정의 날과 견줘요
        self.role, self.events, self.sources, self.class_docs = role, events, sources, set(class_docs)
        self.looked, self.listed = set(), {}  # AI에게 보여 준 목록, ref → 원 일정
        self.tools = {"events_to_change": self.events_to_change, "move_event": self.move_event, "add_event": self.add_event,
                      "set_closed_day": self.set_closed_day, "add_busy": self.add_busy}

    def specs(self):
        closed = ({"description": ORDER + "원 전체가 쉬는 날(휴원·방학)을 정하거나 없앤다. 선생님 한 사람이 쉬는 것은 add_busy다. "
                                  "events_to_change나 documents로 ref를 본 다음 차례에 부른다.",
                   "args": {"refs": "일정이나 자료 조각. " + REFS, "title": "자료 조각으로 새로 정할 때만. " + NAME,
                            "quote": "자료 조각으로 새로 정할 때만. " + QUOTE, "date": DAY, "end_date": END,
                            "cancel": "쉬는 날을 없애 달라는 말이면 yes, 아니면 빈 글"}} if self.role in CLOSED_DAY_ROLES else
                  {"description": "원 전체가 쉬는 날(휴원·방학)을 정하거나 늘리거나 없애 달라는 말이면 자료나 일정을 찾지 말고 바로 부른다. "
                                  "누가 정할 수 있는지 앱이 선생님께 알린다. 쉬는 날을 묻기만 하면 쓰지 않는다. 선생님 한 사람이 쉬는 것은 add_busy다.",
                   "args": {"date": DAY}})
        return [
            {"name": "events_to_change",
             "description": "고칠 원 일정을 고르는 목록이에요. 지난 일정과 앞으로의 일정이 ref와 같이 나와요. confirmed가 false면 자료에만 있고 아직 확인하지 않은 일정이에요. "
                            "선생님이 일정을 고쳐 달라고 할 때만 쓴다. 이 목록으로는 답을 쓸 수 없으니 일정을 묻는 말에는 documents나 open_task를 쓴다.",
             "args": {}},
            {"name": "move_event",
             "description": ORDER + "이미 있는 원 일정의 날짜를 바꾼다. events_to_change로 ref를 본 다음 차례에 부른다.",
             "args": {"refs": REFS, "date": "새 날짜 " + DAY, "end_date": END}},
            {"name": "add_event",
             "description": ORDER + "원 일정에 없는 일정을 새로 넣는다. 그 일정이 적힌 자료를 documents로 찾은 다음 차례에 부른다. "
                            "찾은 자료가 다른 일의 자료면 고르지 말고 ref와 quote를 빈 글로 둔다. 그러면 앱이 자료 본문을 보여 준다. 쉬는 날은 set_closed_day를 쓴다.",
             "args": {"ref": "그 일정이 적힌 자료 조각의 ref. 없으면 빈 글", "quote": QUOTE, "title": NAME,
                      "date": DAY, "end_date": END}},
            {"name": "set_closed_day", **closed},
            {"name": "add_busy",
             "description": ORDER + "말한 사람 본인이 상담을 못 받는 바쁜 시간을 넣는다. 원 행사나 아이 일에는 쓰지 않는다.",
             "args": {"date": DAY, "start": "시작 HH:MM(24시간). 말하지 않았으면 빈 글", "end": "끝 HH:MM(24시간). 말하지 않았으면 빈 글",
                      "kind": "; ".join(f"{key}={label}" for key, label in BUSY.items()) + ". 말하지 않았으면 other"}},
        ]

    def call(self, name, args):
        if name == "set_closed_day" and self.role not in CLOSED_DAY_ROLES:  # 무엇을 적었든 못 하는 일이라 값은 보지 않아요
            return self.ask(ONLY_DIRECTOR)
        return super().call(name, args)

    def events_to_change(self, args=None):
        rows = self._all()
        if len(rows) > MAX_LISTED:  # 많으면 오늘과 가까운 일정부터예요
            rows = sorted(rows, key=lambda e: abs(e["date"] - self.today))[:MAX_LISTED]
        self.looked.add("events_to_change")
        refs = {self._key(event): ref for ref, event in self.listed.items()}
        listing = []
        for event in rows:
            ref = refs.setdefault(self._key(event), f"e{len(refs) + 1}")
            self.listed[ref] = event
            listing.append({"ref": ref, "title": mask_sensitive(event["title"]), "date": str(event["date"]),
                            "end_date": event["end_date"] and str(event["end_date"]), "closed": event["closed"],
                            "confirmed": event["confirmed"], "document_title": mask_sensitive(event["document_title"])})
        return {"listing": listing}

    def _all(self):
        return self.events(self.today - BACK, self.today + AHEAD)

    @staticmethod
    def _key(event):
        return event["event_id"] or event["candidate_id"]

    def _refs(self, args, known):
        refs = args["refs"] or []
        refs = [refs] if isinstance(refs, str) else refs
        if not isinstance(refs, list) or any(ref not in known or ref not in self.seen for ref in refs):
            raise ValueError("refs는 앞 차례 found에 나온 ref만 적어요")
        return list(dict.fromkeys(refs))

    def _one(self, refs, *new):
        """고른 일정이 하나로 정해질 때만 돌려줘요. 비슷한 일정(_alike)이 다른 날에도 있으면 고른 일정의 날이 질문에 적혀 있어야 해요.
        AI가 하나만 골랐거나 하나씩 나눠 불러도 여기서 막혀요. 새 날짜로 적은 숫자는 빼고 봐요."""
        rows = sorted((self.listed[ref] for ref in refs), key=lambda e: not e["confirmed"])
        if len({e["date"] for e in rows}) == 1 and all(self._alike(rows[0], e) for e in rows):
            same = [e for e in self._all() if self._alike(rows[0], e)]
            told = self.numbers - Counter(number for on in new if on for number in (on.month, on.day))
            if told[rows[0]["date"].day] or len({e["date"] for e in same}) < 2:
                return rows[0]
            rows = same
        self.ask("\n".join(["어느 일정인가요? 지금 날짜와 같이 다시 말씀해 주세요.", *(
            f"· {e['title']} {span_text(e['date'], e['end_date'], self.today)}" + ("" if e["confirmed"] else " · 확인 전")
            for e in sorted(rows, key=lambda e: e["date"]))]))
        return None

    def move_event(self, args):
        if "events_to_change" not in self.seen:
            return self.events_to_change()
        refs, start, end = self._refs(args, self.listed), day(args, "date"), day(args, "end_date")
        if not refs:
            return self.ask(NO_EVENT)
        if (event := self._one(refs, start, end)) is None:
            return []
        if event["closed"] and self.role not in CLOSED_DAY_ROLES:
            return self.ask(ONLY_DIRECTOR)
        if not (start or end):
            return self.ask(f"‘{event['title']}’ 날짜를 몇 월 며칠로 바꿀까요?")
        return self._change(event, start, end, event["closed"])

    def _change(self, event, start, end, closed):
        """지금 일정에서 날짜·쉬는 날만 바꾼 카드예요. 끝날을 말하지 않으면 원래 길이를 지켜요."""
        if event["event_id"]:  # 확인 전 후보를 맞는 날로 확인하는 것은 담임도 해요
            try:
                check_event_change(self, [event["document_id"]] if event["document_id"] in self.class_docs else [])
            except ApiError as error:
                return self.ask(error.message)
        old, old_end, today = event["date"], event["end_date"], self.today
        start = start or old
        end = self._end(start, end or (old_end and start + (old_end - old)))

        def shown(first, last, off):
            row = field("date", "날짜", span_text(first, last, today), f"{first}~{last or first}")
            return [row, field("closed", "종류", "쉬는 날" if off else "보통 일정", off)] if closed or event["closed"] else [row]

        body = {"document_id": str(event["document_id"]), "title": event["title"], "date": str(start),
                "end_date": end and str(end), "closed": closed}
        before = event["event_id"] or event["candidate_id"]
        if before:
            body["replaces"] = {"event_id": str(before), "date": str(old), "end_date": old_end and str(old_end),
                                "closed": event["closed"]}
        if not event["confirmed"]:
            note = (f"자료에는 {span_text(old, old_end, today)}로 적혀 있어요."
                    if (start, end) != (old, old_end) else self._from(event["document_title"]))
            note += "\n원문 · " + event["quote"] if event.get("quote") else ""
            return self.add(card("event_closed" if closed else "event_add", f"{event['title']} 넣기", None, shown(start, end, closed),
                                 "POST", "/calendar/events", body, note))
        if (start, end, closed) == (old, old_end, event["closed"]):
            return self.ask(f"‘{event['title']}’ 일정은 이미 {span_text(old, old_end, today)}이에요.")
        if start != old and any(e["confirmed"] and e["date"] == start and self._alike(event, e)
                                for e in self.events(start, start)):
            return self.ask(f"‘{event['title']}’ 일정은 {day_text(start, today)}에 이미 하나 있어요. 원 일정에서 확인해 주세요.")
        turned = closed != event["closed"]
        return self.add(card("event_closed" if turned else "event_move",
                             f"{event['title']} " + ("쉬는 날로 정하기" if turned else "날짜 바꾸기"),
                             shown(old, old_end, event["closed"]), shown(start, end, closed),
                             "POST", "/calendar/events", body, self._from(event["document_title"])))

    @staticmethod
    def _alike(one, other):
        """같은 행사, 매주 하는 일의 다른 회, 이름이 글자까지 같아서 말로는 구분되지 않는 일정이에요. 뜻은 보지 않아요."""
        return (one["occasion"] == other["occasion"] or one["title"] == other["title"]
                or one["series"] is not None and one["series"] == other["series"])

    @staticmethod
    def _squeeze(words):
        return "".join(words.split())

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
        # 장부에서 읽은 이름은 원문 인용으로 잇고, 인용이 자료에 실제 있는지는 그대로 대조해요
        raw_quote = word(args, "quote", 500)
        chunk, quote = self.found.get(ref, {}), self._squeeze(raw_quote)
        source = self.sources.get(chunk.get("chunk_id"))
        event = next((e for e in self.events(start, start) if source and quote and e["date"] == start
                      and any(s["document_id"] == source["document_id"] and self._squeeze(s.get("quote") or e["title"]) in quote
                              for s in e["sources"])), None)
        if source is None or not quote or quote not in self._squeeze(chunk["content"]):
            if "sources" in self.seen or not (sources := self.find(title)):
                return self.ask(NO_DOCUMENT)
            self.looked.add("sources")
            return {"listing": [{"ref": c["ref"], "title": c["document_title"], "content": c["content"]} for c in sources],
                    "otherwise": NO_DOCUMENT}
        if closed and source["document_id"] in self.class_docs:
            return self.ask(WHOLE_ONLY)
        end = self._end(start, end)
        if event and event["confirmed"] and not closed:
            return self.ask(f"‘{event['title']}’ 일정은 이미 {day_text(start, self.today)}에 있어요.")
        event = event or {"title": title, "date": start, "end_date": end, "closed": False, "confirmed": False, "event_id": None,
                          "candidate_id": None, "occasion": None, "series": None,
                          "document_id": source["document_id"], "document_title": source["title"]}
        from app.modules.documents import ports as documents_port

        show_source = self._squeeze(title) not in quote or not documents_port.has_written_date(
            raw_quote, start, source.get("effective_date") or self.today)
        event = dict(event, quote=raw_quote if show_source else "")
        return self._change(event, start, end or event["end_date"], closed)

    def set_closed_day(self, args):
        cancel = str(args["cancel"]).lower() in ("yes", "true")
        if not self.seen & ({"events_to_change"} if cancel else {"events_to_change", "documents"}):
            return self.events_to_change()
        refs = self._refs(args, self.listed if cancel else {**self.listed, **self.found})
        events = [ref for ref in refs if ref in self.listed]
        if not events:
            return self.ask(NO_EVENT) if cancel else self._new(args, refs[0] if refs else "", True)
        if (event := self._one(events, *(() if cancel else (day(args, "date"), day(args, "end_date"))))) is None:
            return []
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
