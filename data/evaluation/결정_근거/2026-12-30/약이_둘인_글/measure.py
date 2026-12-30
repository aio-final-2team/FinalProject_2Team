"""[TEST] 한 글에 약이 둘 이상인지 돌봄 읽기 AI가 알아보는지 실제 AI로 재요. 지어낸 글만 쓰고 DB는 쓰지 않아요.

저장소 최상위에서: PYTHONPATH=.:apps/api python measure.py meds 3 > raw/meds.jsonl
채점: python measure.py score raw/meds.jsonl
"""
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
BANK = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))


def run(job):
    """화면이 날을 정한 요청처럼 빈 칸과 약 수만 읽어요."""
    from agents.ask import About, Door
    from app.core.constants import MEDICATION_FIELDS
    from app.modules.requests import care_read
    case, turn = job
    filled, start = case.get("filled", {}), time.monotonic()
    try:
        got = care_read.propose("medication", case["q"], [k for k in MEDICATION_FIELDS if not filled.get(k)],
                                Door("투약·귀가 읽기", About(("하늘",))), sent=date.fromisoformat(BANK["today"]), children=["하늘"], filled=filled)
    except Exception as error:  # AI가 답하지 못한 것은 틀림과 따로 세요
        got = {"error": type(error).__name__}
    return dict(id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), got=got)


def score(path):
    cases = {c["id"]: c for c in BANK["cases"]}
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]
    count, by, wrong = Counter(), Counter(), Counter()
    for row in rows:
        case, got = cases[row["id"]], row["got"]
        if "error" in got:
            count["AI가 답하지 못함"] += 1
            continue
        many = got.get("many_medications") is True
        name = got.get("medication_name")
        # 이름은 "기침약"을 "기침약 시럽"처럼 더 적어도 같은 약이에요. 다른 약의 이름만 틀림으로 세요
        other = bool(case.get("name") and name and case["name"] not in name and name not in case["name"])
        why = "둘을 하나로 봄" if case["many"] and not many else "하나를 둘로 봄" if many and not case["many"] else "다른 약의 이름" if other else None
        count[why or "맞음"] += 1
        by[case["group"], why is None] += 1
        if why:
            wrong[why, case["id"], case["q"], str(got)] += 1
    print("==", count["맞음"], "/", len(rows), dict(count))
    for group in dict.fromkeys(c["group"] for c in cases.values()):
        print("  ", group, by[group, True], "/", by[group, True] + by[group, False])
    seconds = sorted(r["seconds"] for r in rows)
    print("   가운데", seconds[len(seconds) // 2], "초")
    for key, n in sorted(wrong.items()):
        print("   틀림", n, *key, sep=" | ")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2])
        sys.exit()
    from app.core import ai_runs
    ai_runs.record = lambda **_: None
    with ThreadPoolExecutor(6) as pool:
        for row in pool.map(run, [(c, t) for t in range(1, int(sys.argv[2]) + 1) for c in BANK["cases"]]):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
