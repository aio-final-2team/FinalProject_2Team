"""[TEST] 행사 이름으로 말한 날을 실제 AI가 맞게 읽는지 재요. 저장소 루트에서 PYTHONPATH=apps/api:. 로 돌려요.

python measure.py <판 이름> <반복> <결과.jsonl>   (원 일정을 받지 않는 옛 판이면 일정 없이 불러요)"""

import inspect
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요. 늦게 부르면 첫 호출들이 그 시간만큼 멈춰요
from agents.ask import About, Door
from app.core import parent_ask
from app.modules.requests import care_read

HERE = Path(__file__).resolve().parent
BANK = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
TODAY = date.fromisoformat(BANK["today"])


def given(function):
    return {"events": BANK["events"]} if "events" in inspect.signature(function).parameters else {}


def plan_ok(case, got):
    if got["source"] != "ai":
        return None  # 시간 안에 답을 못 받음
    seen, send = got["look"] + got.get("remaining", []), got["send"] or {}
    ok = True
    if "need" in case:
        ok &= any(row["what"] == "supplies" and row.get("need") == case["need"] for row in seen)
    if "look" in case:
        ok &= [[r["what"], r["from"], r["to"]] for r in got["look"]] == [case["look"]]
    if "what" in case:
        ok &= any(row["what"] == case["what"] for row in got["look"]) and not send
    if "not_today" in case:
        ok &= not got["look"] and any(r["what"] == case["not_today"] and r["reason"] == "invalid" for r in seen)
    if "send" in case:
        kind, *days = case["send"]
        ok &= send.get("type") == kind and send.get("date") in days
    return bool(ok)


def one(job):
    kind, case, turn = job
    if kind == "plan":
        got = parent_ask.plan(case["q"], today=TODAY, **given(parent_ask.plan))
        ok = plan_ok(case, got)
    else:
        fields = [k for k in care_read.READABLE[case["type"]]] + [care_read.DATE_FIELD]
        got = care_read.propose(case["type"], case["q"], fields, Door("투약·귀가 읽기", About(())), sent=TODAY, **given(care_read.propose))
        day = got.get(care_read.DATE_FIELD)
        ok = (day if day in (None, "check") else str(day)) == case["want"]
    return {"version": sys.argv[1], "kind": kind, "id": case["id"], "group": case["group"], "q": case["q"], "turn": turn, "ok": ok, "got": got}


if __name__ == "__main__":
    jobs = [(kind, case, turn) for turn in range(int(sys.argv[2])) for kind in ("plan", "read") for case in BANK[kind]]
    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(one, jobs))
    Path(sys.argv[3]).write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows), encoding="utf-8")
    for kind in ("plan", "read"):
        for group in dict.fromkeys(r["group"] for r in rows):
            mine = [r for r in rows if (r["kind"], r["group"]) == (kind, group)]
            print("[TEST]", sys.argv[1], kind, group, f"{sum(r['ok'] is True for r in mine)}/{len(mine)}",
                  "답 못 받음", sum(r["ok"] is None for r in mine), "틀림", sorted({r["id"] for r in mine if r["ok"] is False}))
