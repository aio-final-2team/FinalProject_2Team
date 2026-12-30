"""선생님이 말로 시킨 일의 확인 카드예요. 여기서는 바꾸지 않아요. 화면이 누른 사람 권한으로 steps를 불러요.

담당 모듈(일정·기록)은 Offers를 이어받아 카드(cards)나 되묻는 문장(asks)만 만들어요. DB를 부르지 않아 mock도 같이 써요.
AI가 준 값은 형식만 보고, 틀리면 ValueError로 돌려보내 다음 차례에 고치게 해요.
"""

from datetime import date, time, timedelta

WEEKDAYS = "월화수목금토일"
API = "/api/v1"
ORDER = ("선생님이 바꾸거나 남겨 달라고 할 때만 쓴다. 묻기만 하면 쓰지 않는다. 말에 없는 값은 지어내지 말고 빈 글로 둔 채 부른다. "
         "빈 글이면 앱이 선생님께 그 값만 묻는다. 대상이 둘이면 두 번 부른다. ")
GUIDE = """

## 선생님이 시키는 말
question이 묻는 말이 아니라 원 일정·쉬는 날·관찰 기록·바쁜 시간을 바꾸거나 넣거나 남겨 달라는 말이면 아래를 따른다. 물음 없이 바뀐 사실만 알려 주는 말도 앱에 그렇게 고쳐 달라는 말이다.
- 이때 할 일은 답할 근거 찾기가 아니라 그 일을 하는 도구 부르기다. 바뀐 내용이 자료에 없어도 된다. 도구는 확인 카드만 만들고 실제로 바꾸는 것은 사람이 누를 때다.
- 날짜·시각·아이 이름이 빠졌어도 그 도구를 부르고 빠진 인자만 빈 글로 둔다. 너에게는 되묻는 글을 쓸 칸이 없고, 도구를 빈 글로 부르는 것이 되묻는 방법이다. 공통 규칙의 "정보가 빠졌으면 도구를 부르지 말고"는 이 도구들에는 쓰지 않는다. 빠진 값을 documents에서 찾지 않는다.
- 선생님이 말한 바로 그 일정을 고른다. 하는 일이 다른 일정으로 대신하지 않는다. 지난 일정도 고칠 수 있다.
- 시키는 말과 묻는 말이 같이 있으면 시키는 말의 도구를 먼저 부른다.
- 기존 관찰을 고치거나 지워 달라면 add_record의 operation을 edit 또는 delete로 부른다. 새 기록(create)으로 바꾸지 않는다. 앱이 지원 범위와 직접 고칠 곳을 안내한다.
- 날짜는 셈하지 말고 이 표에서 옮긴다. 한 주는 월요일에 시작한다. 오늘 {today}, 내일 {tomorrow}, 모레 {after}
{weeks}
묻기만 하는 말이면 위 도구를 쓰지 않고 방법대로 근거를 찾는다."""
STUCK = "말씀하신 일을 확인 카드로 만들지 못했어요. 무엇을 어떻게 할지 한 번 더 적어 주세요."


def guide(today):
    """자료 찾는 AI의 지시문 끝에 붙여요. 요일이 든 날짜는 AI가 셈하면 틀려서 표로 줘요."""
    def named(day):
        return f"{day}({WEEKDAYS[day.weekday()]})"
    monday = today - timedelta(days=today.weekday())
    weeks = "\n".join(f"  - {name}: " + ", ".join(named(monday + timedelta(days=7 * week + n)) for n in range(7))
                      for week, name in enumerate(("지난주", "이번 주", "다음 주", "다다음 주"), -1))
    return GUIDE.format(today=named(today), tomorrow=named(today + timedelta(days=1)), after=named(today + timedelta(days=2)), weeks=weeks)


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
