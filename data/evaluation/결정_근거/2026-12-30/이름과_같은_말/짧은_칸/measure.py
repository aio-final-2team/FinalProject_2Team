"""[TEST] 이름을 가렸다는 설명이 붙어도 짧은 칸만 내는 AI의 답이 그대로인지 실제 AI로 재요. DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 5 > raw/after.jsonl
채점: python measure.py score raw/before.jsonl raw/after.jsonl
"""
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)


def run(job):
    kind, case, turn, spec = job
    day, names, child = date.fromisoformat(spec["today"]), tuple(spec["names"]), spec["child"]
    try:
        if kind == "plan":  # 서버처럼 이 아이 이름까지 모두 가려요
            got = parent_ask.plan(case["q"], names=(child, *names), today=day)
            send, look = got["send"] or {}, {row["what"] for row in got["look"]}
            ok = None if got["source"] != "ai" else (
                (set(case["look"]) <= look if "look" in case else not look) and (send.get("type") in case["send"] if "send" in case else not send)
                and ("date" not in case or send.get("date") == case["date"]) and (got["risk_level"] == "urgent") == bool(case.get("urgent")))
        else:
            fields = [*care_read.READABLE[case["type"]], care_read.DATE_FIELD]
            got = care_read.propose(case["type"], case["q"], fields, Door("투약·귀가 읽기", About(names, (child,))), sent=day, children=(child,))
            ok = all(got.get(key) == value for key, value in case["want"].items())
    except ModelError as error:
        got, ok = str(error), None
    return dict(kind=kind, id=case["id"], turn=turn, q=case["q"], ok=ok, got=got)


def score(*paths):
    per = []
    for path in paths:
        rows, right = [json.loads(line) for line in Path(path).read_text().splitlines()], defaultdict(list)
        print(f"== {path}")
        for kind in ("plan", "read"):
            mine = [r["ok"] for r in rows if r["kind"] == kind]
            print(f"{kind}: {mine.count(True)}/{mine.count(True) + mine.count(False)} · 답 못 받음 {mine.count(None)}")
        for r in rows:
            if r["ok"] is not None:
                right[r["id"]].append(r["ok"])
            if r["ok"] is False:
                print("  틀림", r["id"], r["turn"], r["q"], json.dumps(r["got"], ensure_ascii=False), sep=" | ")
        per.append(right)
    if len(per) == 2:
        old, new = per
        print("원래 다 맞다가 절반 넘게 틀린 문항:", [i for i in old if new.get(i) and all(old[i]) and sum(new[i]) * 2 < len(new[i])])


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요
    from agents.ask import About, Door
    from agents.llm import ModelError
    from app.core import ai_runs, parent_ask
    from app.modules.requests import care_read

    ai_runs.record = lambda **_: None
    spec = json.loads((HERE / "cases.json").read_text())
    jobs = [(kind, c, t, spec) for t in range(1, int(sys.argv[1]) + 1) for kind in ("plan", "read") for c in spec[kind]]
    with ThreadPoolExecutor(3) as pool:
        for row in pool.map(run, jobs):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
