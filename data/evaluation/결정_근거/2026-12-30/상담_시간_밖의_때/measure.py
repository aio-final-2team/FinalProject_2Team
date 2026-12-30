"""[TEST] 보호자가 바란 때를 실제 AI가 읽은 값이, 원이 상담하는 시간의 안인지 밖인지까지 맞는지 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 3 > raw/after.jsonl   (옛 판도 같은 파일로 재요)
채점: python measure.py score raw/before.jsonl raw/after.jsonl
채점은 앱의 셈(settle_wish)을 쓰지 않고 여기서 따로 세요. AI가 답하지 못한 것은 틀린 것과 따로 세요.
"""
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
OUTSIDE = ("저녁", "주말·쉬는 날", "이른 아침", "경계(시간 밖)")
AT_ONCE = 3  # 같은 AI를 쓰는 다른 시험을 막지 않게 세 개씩만 불러요


def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:])


def cells(wishes, spec):
    """바란 때 가운데 원이 상담하는 날·시간에 닿는 30분 칸이에요. 비어 있으면 시간 밖이에요."""
    today, (opens, closes) = datetime.fromisoformat(spec["now"]).date(), map(minutes, spec["open"])
    found = set()
    for one in wishes or [{}]:
        lo, hi = {"am": (0, 720), "pm": (720, 1440)}.get(one.get("part_of_day"), (0, 1440))
        if "after" in one or "before" in one:
            lo, hi = minutes(one.get("after", "00:00")), minutes(one["before"]) if "before" in one else 1440
        for n in range(1, 15):
            day = today + timedelta(days=n)
            iso = str(day)
            if (day.weekday() > 4 or iso in spec["closed"] or iso in one.get("except_dates", ())
                    or not one.get("date_from", iso) <= iso <= one.get("date_to", iso)
                    or day.weekday() not in (one.get("weekdays") or range(7))):
                continue
            found |= {(iso, at) for at in range(opens, closes, 30) if at < hi and lo < at + 30}
    return found


def options(wish):
    wish = wish or {}
    return [{k: v for k, v in one.items() if k != "others"} for one in (wish, *wish.get("others", ()))]


def judge(case, wish, spec):
    got = cells(options(wish), spec)
    ok = any(got == cells(gold, spec) for gold in (case["gold"], *case.get("also", ())))
    return ok and (not case.get("must") or any(case["must"].items() <= one.items() for one in options(wish)))


def run(job):
    from app.modules.consultations import slots
    spec, case, turn = job
    calls, start = [], time.monotonic()

    def ask(*args, **kwargs):
        try:
            calls.append(dict(answer=REAL(*args, **kwargs)))
        except Exception as error:
            calls.append(dict(error=type(error).__name__, says=str(error)[:120], at=datetime.now().astimezone().isoformat(timespec="seconds")))
            raise
        return calls[-1]["answer"]

    LOCAL.ask = ask
    wish = slots.read_preference(case["q"], datetime.fromisoformat(spec["now"]))
    return dict(id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), wish=wish, calls=calls)


def score(*paths):
    spec = json.loads((HERE / "cases.json").read_text())
    cases = {c["id"]: c for c in spec["cases"]}
    per = []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        lost = [r for r in rows if any("error" in c for c in r["calls"])]
        rows = [r for r in rows if r not in lost]
        good, false, wrong, right = Counter(), [], Counter(), defaultdict(list)
        for r in rows:
            case = cases[r["id"]]
            ok = judge(case, r["wish"], spec)
            good[case["group"], ok] += 1
            right[r["id"]].append(ok)
            if cells(case["gold"], spec) and not cells(options(r["wish"]), spec):
                false.append(r["id"])
            if not ok:
                wrong[r["id"], case["q"], json.dumps(r["wish"], ensure_ascii=False)] += 1
        per.append(right)
        print(f"== {path}")
        for group in dict.fromkeys(c["group"] for c in cases.values()):
            print(f"{group}: {good[group, True]}/{good[group, True] + good[group, False]}")
        outside = [sum(good[g, ok] for g in OUTSIDE) for ok in (True, False)]
        print("시간 밖 모두:", outside[0], "/", sum(outside), "· 시간 안인데 밖이라고 함:", len(false), false or "")
        seconds = sorted(r["seconds"] for r in rows)
        print("가운데", seconds[len(seconds) // 2], "초 · AI가 답하지 못함", len(lost))
        for r in lost:
            print("  답 없음", r["id"], *(f"{c['error']} {c['at']}" for c in r["calls"] if "error" in c), sep=" | ")
        for key, n in sorted(wrong.items()):
            print("  틀림", n, *key, sep=" | ")
    if len(per) == 2:
        old, new = per
        worse = [i for i in old if i in new and all(old[i]) and sum(new[i]) * 2 < len(new[i])]
        print("원래 다 맞다가 절반 넘게 틀린 문항:", len(worse), worse)


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    import threading

    from app.core import ai_runs
    from app.modules.consultations import slots
    ai_runs.record = lambda **_: None
    LOCAL, REAL = threading.local(), slots.ask
    slots.ask = lambda *args, **kwargs: LOCAL.ask(*args, **kwargs)
    assert os.getenv("LLM_MODEL_SUPERVISOR"), "실제 AI 이름이 없으면 규칙만 재게 돼요"
    spec = json.loads((HERE / "cases.json").read_text())
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(run, [(spec, c, t) for t in range(1, int(sys.argv[1]) + 1) for c in spec["cases"]]):
            print(json.dumps(row, ensure_ascii=False), flush=True)
