"""[TEST] 묻고 전하기 문항만 두 판에서 같은 때에 다시 재고, AI가 낸 답 그대로와 걸린 시간·실패 까닭을 남겨요. DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python plan_again.py 10 > raw/plan_after.jsonl
채점: python plan_again.py score raw/plan_before.jsonl raw/plan_after.jsonl
"""
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)


def run(job):
    case, turn, spec = job
    calls, start = [], time.monotonic()

    class Outside:
        """서버의 '묻고 전하기 계획' 자리와 같은 모델이에요. 두 번까지 겹쳐 부르니 부를 때마다 한 줄씩 남겨요."""

        def json(self, system, user):
            row = dict(began=round(time.monotonic() - start, 2), sent=json.loads(user)["text"])
            calls.append(row)
            try:
                row["answer"] = OpenAIModel("SUPERVISOR", timeout=8.0, retry_delays=()).json(system, user)
                return row["answer"]
            except Exception as error:
                row["error"] = f"{type(error).__name__} {getattr(error, 'error_type', None)} {error}"[:200]
                raise
            finally:
                row["ended"] = round(time.monotonic() - start, 2)

    got = parent_ask.plan(case["q"], names=(spec["child"], *spec["names"]), today=date.fromisoformat(spec["today"]), model=Outside())
    seconds = round(time.monotonic() - start, 2)
    send, look = got["send"] or {}, {row["what"] for row in got["look"]}
    ok = None if got["source"] != "ai" else (
        (set(case["look"]) <= look if "look" in case else not look) and (send.get("type") in case["send"] if "send" in case else not send)
        and ("date" not in case or send.get("date") == case["date"]) and (got["risk_level"] == "urgent") == bool(case.get("urgent")))
    return dict(id=case["id"], turn=turn, q=case["q"], ok=ok, seconds=seconds, got=got, calls=calls)


def score(*paths):
    for path in paths:
        rows, per = [json.loads(line) for line in Path(path).read_text().splitlines()], defaultdict(Counter)
        for r in rows:
            per[r["id"]][r["ok"]] += 1
        took = sorted(r["seconds"] for r in rows)
        print(f"== {path}\n맞음 {sum(r['ok'] is True for r in rows)}/{len(rows)} · 틀림 {sum(r['ok'] is False for r in rows)} · 답 못 받음 {sum(r['ok'] is None for r in rows)}"
              f" · 가운데 {took[len(took) // 2]}초 · 열에 아홉 {took[len(took) * 9 // 10]}초 · 두 번 부름 {sum(len(r['calls']) > 1 for r in rows)}")
        print("  문항별 맞음:", {i: c[True] for i, c in per.items()})
        for r in rows:
            if r["ok"] is not True:
                print("  ", "틀림" if r["ok"] is False else "답 못 받음", r["id"], r["turn"], r["seconds"], json.dumps(r["calls"], ensure_ascii=False)[:700], sep=" | ")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요
    from agents.llm import OpenAIModel
    from app.core import ai_runs, parent_ask

    ai_runs.record = lambda **_: None
    spec = json.loads((HERE / "cases.json").read_text())
    with ThreadPoolExecutor(2) as pool:
        for row in pool.map(run, [(c, t, spec) for t in range(1, int(sys.argv[1]) + 1) for c in spec["plan"]]):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
