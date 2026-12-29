"""답이 가리키는 상담 후보 시간이 정답의 후보 시간과 같은지 세요. 정답은 원래 문항에 있던 것 그대로예요."""
import json
from datetime import date, timedelta
from pathlib import Path


def slots(p, base):
    if p is None:  # 희망한 때를 적지 않은 글이에요.
        return None
    found, skip = set(), set(p.get("except_dates") or [])
    day = date.fromisoformat(p.get("date_from") or str(base))
    last = date.fromisoformat(p["date_to"]) if p.get("date_to") else base + timedelta(14)
    while day <= min(last, base + timedelta(21)):
        if str(day) not in skip and (not p.get("weekdays") or day.weekday() in p["weekdays"]):
            for h in range(16, 42):
                start, end = (f"{x // 2:02d}:{'30' if x % 2 else '00'}" for x in (h, h + 1))
                part = p.get("part_of_day")
                if not ((part == "am" and h >= 24) or (part == "pm" and h < 24)
                        or (p.get("after") and start < p["after"]) or (p.get("before") and end > p["before"])):
                    found.add((str(day), start))
        day += timedelta(1)
    return found


rows = [json.loads(line) for line in (Path(__file__).parent / "results.jsonl").open(encoding="utf-8")]
for suite, base in (("12-17", date(2026, 12, 17)), ("12-23", date(2026, 12, 23))):
    for part in ("글 전체", "구절"):
        for revision in ("before", "after"):
            picked = [r for r in rows if (r["suite"], r["part"], r["revision"]) == (suite, part, revision)]
            if picked:
                good = sum(slots(r["actual"], base) == slots(r["expected"], base) for r in picked)
                timed = [r for r in picked if suite == "12-23" and ((r["expected"] or {}).get("after") or (r["expected"] or {}).get("before"))]
                lost = sum(not ((r["actual"] or {}).get("after") or (r["actual"] or {}).get("before")) for r in timed)
                print(suite, part, revision, f"후보 시간 같음 {good}/{len(picked)}", f"적힌 시각이 빠짐 {lost}/{len(timed)}")
