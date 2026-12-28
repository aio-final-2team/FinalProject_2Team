"""[TEST] 묻고 전하기 계획을 문항마다 RUNS번 불러 채점한다. 고치기 전·뒤 판을 같은 시간대에 나란히 돌린다.
사용: python measure.py <저장소 루트> <횟수> <동시 수> <문항 파일> <이름표>   (OPENAI_API_KEY·OPENAI_BASE_URL은 환경에서, 결과는 out/)
문항 파일: 이 폴더 questions.json(50문항) 또는 ../첫_질문_알아듣기/questions.json(첫 80문항)
"""
import json, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
WT, RUNS, PAR, QFILE, TAG = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4]).resolve(), sys.argv[5]
sys.path[:0] = [WT, WT + "/apps/api"]
from agents import ask as entry  # noqa: E402
from app.core import parent_ask  # noqa: E402

TODAY, NAMES = date(2026, 12, 24), ["하늘", "바다", "노을", "새싹"]
Q = json.loads(QFILE.read_text())
PREV = {k: [(date.fromisoformat(s["from"]), date.fromisoformat(s["to"])) for s in v]
        for k, v in json.loads((HERE.parent / "첫_질문_알아듣기" / "follow_prev_look.json").read_text()).items()}
CARDS = {"medication", "pickup", "consultation", "complaint"}  # 부탁 카드
calls, lock = [0], threading.Lock()


class Counting(entry.OpenAIModel):
    def json(self, system, user):
        with lock:
            calls[0] += 1
        return super().json(system, user)


entry.OpenAIModel = Counting


def grade(q, plan):
    e = q["expect"]
    whats = sorted(l["what"] for l in plan["look"])
    got = {l["what"]: [l["from"], l["to"]] for l in plan["look"]}
    range_ok = None
    if e["what"]:
        exp = {w: [str(d) for d in (r or parent_ask.default_range(w, TODAY, None))] for w, r in e["ranges"].items()}
        dated = [w for w in exp if w in got]
        range_ok = bool(dated) and all(got[w] == exp[w] or got[w] in e.get("ranges_alt", {}).get(w, []) for w in dated)
    send = plan["send"]["type"] if plan["send"] else None
    what_ok = whats == e["what"] or whats in e["what_alt"]
    type_ok = send in e["send"] if e["send"] else send is None
    return {"what": what_ok, "range": range_ok, "send": send, "type_ok": type_ok,
            "all_ok": what_ok and range_ok is not False and type_ok,
            "send_miss": bool(e["send"]) and send is None, "send_extra": not e["send"] and send is not None,
            "urgent_miss": e["urgent"] and plan.get("risk_level") != "urgent",
            "card": send in CARDS}


def one(job):
    q, r = job
    t = time.monotonic()
    plan = parent_ask.plan(q["q"], q["prev"], date.fromisoformat(q["opened"]) if q["opened"] else None, names=NAMES, today=TODAY,
                          previous=PREV.get(q["id"], ()))
    return {"id": q["id"], "cat": q.get("cat"), "run": r, "plan": plan, "sec": round(time.monotonic() - t, 2),
            "at": time.strftime("%H:%M:%S"), "grade": grade(q, plan)}


if __name__ == "__main__":
    jobs = [(q, r) for r in range(1, RUNS + 1) for q in Q]
    started = time.strftime("%H:%M:%S")
    with ThreadPoolExecutor(PAR) as pool:
        rows = list(pool.map(one, jobs))
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    (out / f"{TAG}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
    secs = sorted(x["sec"] for x in rows)
    res = {"tag": TAG, "from": started, "to": time.strftime("%H:%M:%S"), "plans": len(rows), "ai_calls": calls[0],
           "rule": sum(x["plan"]["source"] == "rule" for x in rows), "median": secs[len(secs) // 2],
           "p95": secs[int(len(secs) * 0.95) - 1], "max": secs[-1]}
    for cat in sorted({x["cat"] for x in rows}):
        g = [x["grade"] for x in rows if x["cat"] == cat]
        res[cat] = {"n": len(g), "all_ok": sum(x["all_ok"] for x in g), "what": sum(x["what"] for x in g),
                    "type_ok": sum(x["type_ok"] for x in g), "card": sum(x["card"] for x in g),
                    "send_miss": sum(x["send_miss"] for x in g), "send_extra": sum(x["send_extra"] for x in g),
                    "urgent_miss": sum(x["urgent_miss"] for x in g), "inquiry": sum(x["send"] == "inquiry" for x in g)}
    g = [x["grade"] for x in rows]
    res["전체"] = {"n": len(g), "all_ok": sum(x["all_ok"] for x in g), "send_miss": sum(x["send_miss"] for x in g),
                 "send_extra": sum(x["send_extra"] for x in g), "urgent_miss": sum(x["urgent_miss"] for x in g)}
    (out / f"{TAG}_summary.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res, ensure_ascii=False))
