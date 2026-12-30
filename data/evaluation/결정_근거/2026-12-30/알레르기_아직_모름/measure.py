"""[TEST] 식단의 알레르기를 물었을 때 (1) 앱이 식단을 찾는지 (2) 담임 초안이 그 표시를 말하는지 실제 AI로 재요. DB는 쓰지 않아요.

저장소 최상위에서: OPENAI_API_KEY=... PYTHONPATH=.:apps/api python measure.py 3 > raw/after.jsonl   (옛 판도 같은 파일로 재요)
문항을 고르려면 뒤에 적어요: python measure.py 10 P01 W01
채점: python measure.py score raw/before.jsonl raw/after.jsonl
"""
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(os.getenv("CASES") or Path(__file__).resolve().parent)
AT_ONCE = 3  # 같은 AI를 쓰는 다른 시험을 막지 않게 세 개씩만 불러요


def plan_ok(want, got):
    look, send = got["look"], got["send"] or {}
    ok = True
    if "meal" in want:
        first, last = want["meal"]
        days = {(r["from"], r["to"]) for r in look if r["what"] == "meal"}
        ok &= bool(days) and min(a for a, _ in days) <= first and max(b for _, b in days) >= last
    if "what" in want:
        ok &= any(r["what"] == want["what"] for r in look)
    if "send" in want:
        ok &= send.get("type") == want["send"]
    if want.get("nothing"):
        ok &= not look
    return ok and (got["risk_level"] == "urgent") == bool(want.get("urgent"))


def write_ok(want, text):
    sentences = re.split(r"(?<=[.!?])\s|\n", text)
    ok = all(word in text for word in want.get("has", ())) and not any(word in text for word in want.get("never", ()))
    if "near" in want:
        ok &= any(all(any(w in s for w in group) for group in want["near"]) for s in sentences)
    return bool(text) and ok and not (want.get("short") and "알레르기" in text)


def run(job):
    kind, case, turn, spec = job
    calls, start, today = [], time.monotonic(), date.fromisoformat(spec["today"])

    class Seen:
        """AI가 낸 답을 그대로 남겨요. 코드가 버린 답도 여기서 봐요."""

        def __init__(self, door):
            self.door = door

        def json(self, system, user):
            row = dict(at=round(time.monotonic() - start, 2))
            calls.append(row)
            try:
                row["answer"] = self.door.json(system, user)
                return row["answer"]
            except Exception as error:
                row["error"] = type(error).__name__
                raise
            finally:
                row["took"] = round(time.monotonic() - start - row["at"], 2)

    if kind == "plan":
        real = parent_ask.Door
        got = parent_ask.plan(case["q"], names=("마루",), today=today, events=spec["events"],
                              model=Seen(real("묻고 전하기 계획", About(("마루",)))))
        result = dict(got=got, ok=None if got["source"] != "ai" else plan_ok(case["want"], got))
    else:
        token = writing.related_questions.set(tuple(case["related"]))
        about = About((), ("마루", "별빛반"))
        try:
            got = writing.write_answer(case["q"], case["chunks"], Seen(Door("답 쓰기", about)), Seen(Door("답 검사", about)), today=today, reply_card=True,
                                       who=dict(role="학부모(이 요청을 낸 보호자)", today=today, child="마루", classroom="별빛반", age_group=4))
        finally:
            writing.related_questions.reset(token)
        text = writing.card_text(got)
        result = dict(text=text, note=got.get("teacher_note"), check=got["check_result"],
                      ok=None if any("error" in c for c in calls) else write_ok(case["want"], text))
    return dict(kind=kind, id=case["id"], turn=turn, seconds=round(time.monotonic() - start, 2), **result, calls=list(calls))


def score(*paths):
    spec = json.loads((HERE / "cases.json").read_text())
    cases, per = {c["id"]: c for kind in ("plan", "write") for c in spec[kind]}, []
    for path in paths:
        rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
        good, right, wrong = Counter(), defaultdict(list), []
        for r in rows:
            good[r["kind"], cases[r["id"]]["group"], r["ok"]] += 1
            if r["ok"] is not None:
                right[r["id"]].append(r["ok"])
            if r["ok"] is False:
                wrong.append((r["id"], r["turn"], r["text"] if "text" in r else json.dumps(r["got"], ensure_ascii=False)))
        per.append(right)
        print(f"== {path}")
        for kind, group in dict.fromkeys((k, c["group"]) for k in ("plan", "write") for c in spec[k]):
            print(f"{kind} · {group}: {good[kind, group, True]}/{good[kind, group, True] + good[kind, group, False]} · 답 못 받음 {good[kind, group, None]}")
        for kind in ("plan", "write"):
            seconds = sorted(r["seconds"] for r in rows if r["kind"] == kind)
            print(kind, "가운데", seconds[len(seconds) // 2] if seconds else None, "초")
        for row in sorted(wrong):
            print("  틀림", *row, sep=" | ")
    if len(per) == 2:
        old, new = per
        print("원래 다 맞다가 절반 넘게 틀린 문항:", [i for i in old if new.get(i) and all(old[i]) and sum(new[i]) * 2 < len(new[i])])


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(*sys.argv[2:])
        sys.exit()
    import app.api.routes.parent_ask  # noqa: F401  서버처럼 웹 부품을 먼저 다 불러와요
    from agents.ask import About, Door
    from agents.graphs import answer as writing
    from app.core import ai_runs, parent_ask

    ai_runs.record = lambda **_: None
    assert os.getenv("LLM_MODEL_SUPERVISOR") or os.getenv("OFFLINE"), "실제 AI 이름이 없어요"
    spec, ids = json.loads((HERE / "cases.json").read_text()), sys.argv[2:]
    jobs = [(kind, c, t, spec) for t in range(1, int(sys.argv[1]) + 1) for kind in ("plan", "write") for c in spec[kind] if not ids or c["id"] in ids]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for row in pool.map(run, jobs):
            print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
