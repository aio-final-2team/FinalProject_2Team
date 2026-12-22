"""[TEST] 반 모임 후보와 별도로 정한 하원 소요 구간을 대조해요."""
import inspect
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch
from tools.eval_compare import env

env.configure()
from app.api.schemas.meetups import MeetupIn
from app.core import meetups as m

def variant(minutes):
    if minutes == 30:
        return m.candidates
    source = inspect.getsource(m.candidates)
    key = "datetime.combine(day, t, KST)"
    assert source.count(key) == 2
    for sign in ("+", "-"):
        target = f"{key} {sign} timedelta(minutes=30)"
        assert source.count(target) == 1
        source = source.replace(target, target.replace("=30", f"={minutes}"))
    ns = vars(m).copy()
    exec(source, ns)
    return ns["candidates"]

now = datetime(2026, 12, 6, 9, tzinfo=m.KST)
monday = date(2026, 12, 7)
# 첫날만 행사, 이틀 모두 행사, 행사 없음, 주말을 포함해요.
groups = [(0, 0, None), (0, 2, (0, 0)), (1, 3, (1, 2)), (3, 4, None),
          (4, 4, (4, 4)), (5, 6, (5, 5))]
times = [(17.75,), (18.25, 19.25), (18.75, 19.75), (18.5, 20), (17.5, 18.25)]
def day(n):
    return monday + timedelta(days=n)

cases = []
with patch.object(m, "datetime", env.clock(now)):
    methods = {k: variant(k) for k in (15, 30, 60)}
    for g, (start, end, event) in enumerate(groups):
        for i, hours in enumerate(times):
            weekend = start == 5
            body = MeetupIn(title="[TEST]", place="[TEST]", date_from=day(start), date_to=day(end),
                            duration_minutes=(30, 60, 90)[(g+i)%3],
                            preference="weekend_day" if weekend else "weekday_evening")
            events = [] if not event else [dict(date=day(event[0]), end_date=day(event[1]))]
            dismissals = [time(int(h), int(60*(h%1))) for h in hours]
            busy = (15, 30, 45, 60)[(g+2*i)%4]
            results = {}
            for k, fn in methods.items():
                slots = fn(body, dismissals, events)
                values = []
                for slot in slots:
                    a, b = slot["start_at"], slot["end_at"]
                    def overlap(width):
                        delta = timedelta(minutes=width)
                        return not weekend and any(a < t+delta and b > t-delta for t in
                            (datetime.combine(a.date(), h, m.KST) for h in dismissals))
                    clash = any(e["date"] <= a.date() <= e["end_date"] for e in events)
                    assert not overlap(k) and not clash and a > now and a.minute in (0, 30)
                    values.append(dict(start=a, end=b, event=clash, fixed30=overlap(30), busy=overlap(busy)))
                assert len(values) <= 3
                results[k] = values
            cases.append(dict(id=len(cases)+1, start=day(start), end=day(end), events=events,
                              preference=body.preference, minutes=body.duration_minutes,
                              dismissals=dismissals, busy_minutes=busy, results=results))

totals = {}
for k in methods:
    sets = [r["results"][k] for r in cases]
    all_slots = [s for group in sets for s in group]
    totals[k] = dict(empty=sets.count([]), count=len(all_slots),
                     no_clear=sum(not any(not s["busy"] for s in group) for group in sets),
                     **{t: sum(s[t] for s in all_slots) for t in ("event","fixed30","busy")})
assert len(cases) == 30
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", now=now, totals=totals, cases=cases), default=str, ensure_ascii=False, indent=2)+"\n")
print(totals)
