"""[TEST] 투약·하원을 보내기 전에 글에서 할 날을 맞게 읽는지 실제 AI로 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

저장소 최상위에서: PYTHONPATH=.:apps/api python measure.py card|read|first 3 > raw/card.jsonl
card=종류를 먼저 고른 카드의 글, read=날 없이 들어온 요청을 나중에 읽기, first=묻고 전하기 첫 글
채점: python measure.py score raw/card.jsonl raw/read.jsonl raw/first.jsonl
"""
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
BANK = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
TODAY = date.fromisoformat(BANK["today"])
NAMES = ("하늘", "민준")


def run(job):
    kind, case, turn = job
    start = time.monotonic()
    if kind == "read":
        from agents.ask import About, Door
        from app.core.constants import MEDICATION_FIELDS
        from app.modules.requests import care_read
        fields = [*(MEDICATION_FIELDS if case["type"] == "medication" else ("pickup_name", "pickup_relation")), care_read.DATE_FIELD]
        try:
            got = care_read.propose(case["type"], case["q"], fields, Door("투약·귀가 읽기", About(NAMES)), sent=TODAY, events=BANK["events"])
        except Exception as error:  # AI가 답하지 못한 것은 틀림과 따로 세요
            got = {"error": type(error).__name__}
    else:
        from app.core import parent_ask
        closed = {date.fromisoformat(d) for d in BANK["closed"]} | {
            d for n in range(32) if (d := TODAY + timedelta(days=n)).weekday() > 4}
        chosen = {"chosen": case["type"]} if kind == "card" else {}
        got = parent_ask.plan(case["q"], names=NAMES, today=TODAY, events=BANK["events"], closed=closed, **chosen)
    return dict(kind=kind, id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), got=got)


def day_of(kind, got):
    """읽은 날: 날 목록, "none"(날 이야기 없음), "ask"(못 정함), None(AI가 답하지 못함)"""
    if kind == "read":
        if "error" in got:
            return None
        day = got.get("care_date")
        return "none" if not day else "ask" if day == "check" else [str(day)]
    if got["source"] != "ai":
        return None
    send = got["send"] or {}
    return send.get("dates") or [send["date"]] if send.get("dates") or send.get("date") else "ask" if send.get("date_unclear") else "none"


def judge(kind, case, got):
    """(맞음, 있으면 안 되는 일). AI가 답하지 못했으면 맞음은 None이에요."""
    day = day_of(kind, got)
    if day is None:
        return None, []
    want = case.get("want")
    want = "ask" if want == "check" else [want] if kind == "read" and want not in ("none",) else want
    sent = (got.get("send") or {}).get("type")
    ok = (kind == "read" or sent == case["type"]) and (want is None or day == want)
    bad = []
    if want is not None and day == "none" and want not in ("none", [BANK["today"]]):
        bad.append("날을 말했는데 오늘로 보냄")
    if isinstance(day, list) and want is not None and set(day) - set(want if isinstance(want, list) else [BANK["today"]] if want == "none" else []):
        bad.append("글과 다른 날")
    if case["group"] == "등원" and sent == "pickup":
        bad.append("등원을 하원 부탁으로 봄")
    if case["group"] == "하원" and sent != "pickup":
        bad.append("하원 부탁을 놓침")
    return ok, bad


def score(paths):
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]
        if not rows:
            continue
        kind = rows[0]["kind"]
        cases = {c["id"]: c for c in BANK[kind]}
        by, bad, wrong = Counter(), Counter(), Counter()
        for r in rows:
            case = cases[r["id"]]
            ok, no = judge(kind, case, r["got"])
            by[case["group"], ok] += 1
            bad.update((why, r["id"]) for why in no)
            if ok is False:
                wrong[r["id"], case["q"], str((r["got"].get("send") or {}).get("type")), str(day_of(kind, r["got"]))] += 1
        print("==", kind, sum(n for (_, ok), n in by.items() if ok), "/", len(rows), "· AI 답 못 받음", sum(n for (_, ok), n in by.items() if ok is None))
        for group in dict.fromkeys(c["group"] for c in cases.values()):
            print("  ", group, by[group, True], "/", sum(by[group, x] for x in (True, False, None)))
        print("   있으면 안 되는 것:", dict(bad) or 0)
        seconds = sorted(r["seconds"] for r in rows)
        print("   가운데", seconds[len(seconds) // 2], "초 · 7.2초 넘김", sum(s > 7.2 for s in seconds))
        for key, n in sorted(wrong.items()):
            print("   틀림", n, *key, sep=" | ")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2:])
        sys.exit()
    import app.api.routes.parent_ask  # noqa: F401  웹 부품을 먼저 불러와 첫 호출이 그 시간만큼 늦지 않게 해요
    from app.core import ai_runs, parent_ask
    ai_runs.record = lambda **_: None
    parent_ask.DEADLINE = 60
    with ThreadPoolExecutor(6) as pool:
        for row in pool.map(run, [(sys.argv[1], c, t) for t in range(1, int(sys.argv[2]) + 1) for c in BANK[sys.argv[1]]]):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
