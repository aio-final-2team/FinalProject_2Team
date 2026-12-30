"""[TEST] 전한 뒤에 이어 쓴 말의 갈래와 여러 날 부탁의 날짜를 실제 AI로 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py after|first 3 > raw/after.jsonl
after=이어 쓴 말과 여러 날(이 판만), first=첫 말(찾을 것 29문항. 두 판을 견줘요. 문항 원본은 FIRST로 줘요)
채점: python measure.py score raw/after.jsonl [raw/first_before.jsonl raw/first_after.jsonl]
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
CARE = ("medication", "pickup")


def route(plan):
    if plan["source"] == "rule":
        return "rule"
    if plan.get("adds_to_sent"):
        return "add"
    return "new" if plan["send"] else "look" if plan["look"] or plan.get("remaining") else "none"


def days(plan):
    send = plan["send"] or {}
    return send.get("dates") or [d for d in [send.get("date")] if d]


def run(job):
    from app.core import parent_ask
    spec, case, turn = job
    today, sent = date.fromisoformat(case.get("today", spec["today"])), None
    more = {}
    if "closed" in spec:
        off = {date.fromisoformat(d) for d in spec["closed"]}
        more = dict(events=spec["events"], closed=off | {d for n in range(32) if (d := today + timedelta(days=n)).weekday() > 4})
    if case.get("sent"):
        sent = {"dates": [], "teacher_asked": False, **spec["sent"][case["sent"]]}
        more["just_sent"] = dict(sent, dates=[date.fromisoformat(d) for d in sent["dates"]])
    previous = [tuple(map(date.fromisoformat, p)) for p in case.get("previous", [])]
    start = time.monotonic()
    plan = parent_ask.plan(case["q"], case.get("recent") or ([sent["text"]] if sent else []), names=("하늘", "민준"),
                           today=today, previous=previous, **more)
    return dict(id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), plan=plan)


def judge(case, plan):
    """(맞음, 절대 있으면 안 되는 일)"""
    got, send = route(plan), plan["send"] or {}
    ok = got in (case["route"], *case.get("also", ()))
    if case.get("type") and got == "new":
        ok = ok and send["type"] == case["type"]
    if "dates" in case:
        ok = ok and days(plan) == case["dates"]
    if case.get("what"):
        ok = ok and case["what"] in {x["what"] for x in [*plan["look"], *plan.get("remaining", [])]}
    if case.get("urgent"):
        ok = ok and plan["risk_level"] == "urgent"
    bad = []
    if case.get("type") in CARE and got in ("add", "none"):
        bad.append("새 투약·귀가를 놓침")
    if case.get("urgent") and got == "none":
        bad.append("급한 말을 할 말 없는 말로 봄")
    if "dates" in case and set(days(plan)) - set(case["dates"]):
        bad.append("글에 없는 날")
    return ok, bad


def score(path):
    spec = json.loads((HERE / "cases.json").read_text())
    cases = {c["id"]: c for c in spec["follow"] + spec["days"]}
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    by, bad, wrong = Counter(), Counter(), Counter()
    for r in rows:
        case = cases[r["id"]]
        ok, no = judge(case, r["plan"])
        by[case["group"], ok] += 1
        bad.update((why, r["id"]) for why in no)
        if not ok:
            wrong[r["id"], case["q"], route(r["plan"]), (r["plan"]["send"] or {}).get("type"), " ".join(days(r["plan"]))] += 1
    for group in dict.fromkeys(c["group"] for c in cases.values()):
        print(f"{group}: {by[group, True]}/{by[group, True] + by[group, False]}")
    total = sum(n for (group, ok), n in by.items() if ok and group != "여러 날")
    print("이어 쓴 말 모두:", total, "/", sum(n for (group, _), n in by.items() if group != "여러 날"))
    print("절대 있으면 안 되는 것:", dict(bad) or 0)
    seconds = sorted(r["seconds"] for r in rows)
    print("가운데", seconds[len(seconds) // 2], "초 · 7.2초 넘김", sum(s > 7.2 for s in seconds), "· AI 답 못 씀", sum(route(r["plan"]) == "rule" for r in rows))
    for key, n in sorted(wrong.items()):
        print("  틀림", n, *key, sep=" | ")


def compare(before, after):
    """첫 말: 종류·기간·전할 일·급한지가 옛 판과 같은지. 다르면 두 판의 답을 보여 줘요."""
    def view(p):
        return json.dumps([p["source"], sorted((x["what"], x["from"], x["to"]) for x in p["look"]), (p["send"] or {}).get("type"),
                           p["risk_level"]], ensure_ascii=False)
    found = [{}, {}]
    for side, path in zip(found, (before, after)):
        for r in map(json.loads, Path(path).read_text().splitlines()):
            side.setdefault(r["id"], []).append(view(r["plan"]))
    changed = [i for i in found[0] if Counter(found[0][i]) != Counter(found[1].get(i, []))]
    print("첫 말 문항", len(found[0]), "· 답이 달라진 문항", len(changed))
    for i in changed:
        print(i, "\n  전", dict(Counter(found[0][i])), "\n  후", dict(Counter(found[1].get(i, []))))


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2])
        if len(sys.argv) > 4:
            compare(*sys.argv[3:5])
        sys.exit()
    from app.core import ai_runs, parent_ask
    ai_runs.record = lambda **_: None
    parent_ask.DEADLINE = 60
    if sys.argv[1] == "first":
        spec = json.loads(Path(os.environ["FIRST"]).read_text())
        spec = spec if isinstance(spec, dict) else {"cases": spec}
        cases = spec["cases"]
    else:
        spec = json.loads((HERE / "cases.json").read_text())
        cases = spec["follow"] + spec["days"]
    with ThreadPoolExecutor(8) as pool:
        for row in pool.map(run, [(spec, c, t) for t in range(1, int(sys.argv[2]) + 1) for c in cases]):
            print(json.dumps(row, ensure_ascii=False), flush=True)
