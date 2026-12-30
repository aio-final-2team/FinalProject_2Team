"""[TEST] 지난 상담을 물었을 때 그 상담을 한 날이 찾는 기간에 드는지 실제 AI로 재요. 저장소 루트에서 PYTHONPATH=apps/api:. 로 돌려요.

python measure.py <판 이름> <반복> <결과.jsonl>   상담을 11/13·12/16에 했고 1/5에 잡혀 있는 가상의 집이에요"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요
from app.core import parent_ask

BANK = json.loads((Path(__file__).resolve().parent / "cases.json").read_text(encoding="utf-8"))
TODAY = date.fromisoformat(BANK["today"])


def one(job):
    turn, case = job
    got = parent_ask.plan(case["q"], today=TODAY, events=BANK["events"])
    looks = [r for r in got["look"] if r["what"] == "consultation"]
    found = all(any(r["from"] <= day <= r["to"] for r in looks) for day in case["want"])
    again = [r["reason"] for r in got.get("remaining", []) if r["what"] == "consultation"]  # "기간을 나눠 물어봐 주세요"·"날짜를 다시 알려 주세요"
    return dict(version=sys.argv[1], id=case["id"], group=case["group"], q=case["q"], turn=turn,
                found=None if got["source"] != "ai" else found, asked_again=again, got=got)


if __name__ == "__main__":
    jobs = [(turn, case) for turn in range(int(sys.argv[2])) for case in BANK["plan"]]
    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(one, jobs))
    Path(sys.argv[3]).write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows), encoding="utf-8")
    for group in dict.fromkeys(r["group"] for r in rows):
        mine = [r for r in rows if r["group"] == group]
        print("[TEST]", sys.argv[1], group, f"찾음 {sum(r['found'] is True for r in mine)}/{len(mine)}", "다시 물음", sum(bool(r["asked_again"]) for r in mine),
              "답 못 받음", sum(r["found"] is None for r in mine), "못 찾음", sorted({r["id"] for r in mine if r["found"] is False}))
