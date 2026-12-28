"""선생님이 말로 시킨 일의 확인 카드예요. 여기서는 바꾸지 않아요. 화면이 누른 사람 권한으로 steps를 불러요.

담당 모듈(일정·기록)은 Offers를 이어받아 카드(cards)나 되묻는 문장(asks)만 만들어요. DB를 부르지 않아 mock도 같이 써요.
AI가 준 값은 형식만 보고, 틀리면 ValueError로 돌려보내 다음 차례에 고치게 해요.
"""

from datetime import date, time

WEEKDAYS = "월화수목금토일"
API = "/api/v1"
ORDER = ("선생님이 바꾸거나 남겨 달라고 할 때만 쓴다. 묻기만 하면 쓰지 않는다. 말에 없는 값은 지어내지 말고 빈 글로 둔다. "
         "대상이 둘이면 두 번 부른다. ")


def day_text(day, today):
    year = f"{day.year}년 " if day.year != today.year else ""
    return f"{year}{day.month}월 {day.day}일 ({WEEKDAYS[day.weekday()]})"


def span_text(start, end, today):
    return day_text(start, today) + (f" ~ {day_text(end, today)}" if end else "")


def field(key, label, text, value):
    return {"key": key, "label": label, "text": text, "value": str(value)}


def card(kind, title, before, after, method, path, body=None, note=None):
    return {"kind": kind, "title": title, "before": before, "after": after,
            "steps": [{"method": method, "path": API + path, "body": body}], "note": note}


class Offers:
    """한 담당의 제안 도구예요. specs는 AI가 볼 설명, tools는 도구 이름과 부를 함수예요."""

    def __init__(self, today):
        self.today, self.cards, self.asks, self.returned = today, [], [], set()
        self.found, self.seen = {}, set()  # 자료 조각 ref → 조각, 앞 차례까지 부른 찾기 도구와 본 ref

    def add(self, item):
        if item not in self.cards:
            self.cards.append(item)
        return []

    def ask(self, sentence):
        if sentence not in self.asks:
            self.asks.append(sentence)
        return []

    def call(self, name, args):
        spec = next(spec for spec in self.specs() if spec["name"] == name)
        if not isinstance(args, dict) or set(args) - set(spec["args"]):
            raise ValueError(f"인자는 {', '.join(spec['args'])}만 받아요")
        return self.tools[name]({key: args.get(key) or "" for key in spec["args"]})


def word(args, key, limit=100):
    value = args[key]
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise ValueError(f"{key}는 {limit}자 이내 글이에요")
    return value.strip()


def day(args, key):
    if not (value := word(args, key)):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{key}는 YYYY-MM-DD예요. 말에 없으면 빈 글로 둬요") from None


def clock(args, key):
    if not (value := word(args, key)):
        return None
    try:
        return time.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        raise ValueError(f"{key}는 HH:MM이에요. 말에 없으면 빈 글로 둬요") from None
