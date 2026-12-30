"""시각 칸의 형식 변환. Buddy careClock의 시각/분/반 허용선을 그대로 옮겨요."""

import re

HOURS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "열한": 11, "열두": 12}
HOUR = r"(\d{1,2}|열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)"
TIME = rf"(오전|오후)?\s*{HOUR}\s*(시(?!간)(\s*(반|\d{{1,2}}\s*분?))?|[:：.]\d{{2}}(?!\s*(ml|밀리|㎖)))(\s*(am|pm))?(\s*[전후])?"


def to_hhmm(raw):
    value = re.sub(r"\s+", "", raw).lower()
    value = re.sub(r"^(오전|오후)?(열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)시",
                   lambda m: f"{m[1] or ''}{HOURS[m[2]]}시", value)
    clock = re.match(r"(오전|오후)?(\d{1,2})[:：.](\d{2})(am|pm)?", value)
    if clock:
        period, hour, minute, suffix = clock.groups()
        period = period or {"am": "오전", "pm": "오후"}.get(suffix)
        single = len(hour) == 1
    elif clock := re.fullmatch(r"(\d{2})(\d{2})", value):
        hour, minute = clock.groups()
        period, single = None, False
    elif clock := re.match(r"(오전|오후)?(\d{1,2})시(반|(\d{1,2})분?)?", value):
        period, hour, half, minute = clock.groups()
        minute = "30" if half == "반" else minute or "0"
        single = int(hour) <= 9
    else:
        return None
    rest = value[clock.end():]
    if re.match(r"^[\d분전후~\-]", rest) or re.search(TIME, rest, re.I):
        return None
    hour, minute = int(hour), int(minute)
    if period == "오후" and hour < 12:
        hour += 12
    elif period == "오전" and hour == 12:
        hour = 0
    elif not period and single and 1 <= hour <= 7:
        hour += 12
    return f"{hour:02}:{minute:02}" if hour <= 23 and minute <= 59 else None
