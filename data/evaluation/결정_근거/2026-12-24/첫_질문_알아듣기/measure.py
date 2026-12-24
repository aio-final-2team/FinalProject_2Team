"""[TEST] 80문항 × 3회를 새 판(AI 계획 + 코드 검증)과 지금 방식(화면 낱말 대역)으로 재고 채점한다.
사용: python measure.py <저장소 루트> 3 4 [문항 수] [문항 파일]   (OPENAI_API_KEY·LLM_MODEL_SUPERVISOR는 환경에서, 결과는 out/)
"""
import hashlib, json, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
WT, RUNS, PAR = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
LIMIT = int(sys.argv[4]) if len(sys.argv) > 4 else 80
want = dict(line.split()[::-1] for line in (HERE / "questions.sha256").read_text().splitlines())
for name, digest in want.items():
    assert hashlib.sha256((HERE / name).read_bytes()).hexdigest() == digest, f"{name}가 고정 뒤 바뀌었어요"
sys.path[:0] = [WT, WT + "/apps/api"]

from agents import ask as entry  # noqa: E402
from app.core import parent_ask  # noqa: E402

TODAY = date(2026, 12, 24)
NAMES = ["하늘", "바다", "노을", "새싹"]
QFILE = sys.argv[5] if len(sys.argv) > 5 else "questions.json"  # 이어 묻기·귀가 불만은 follow_ups.json
Q = json.loads((HERE / QFILE).read_text())[:LIMIT]
SENT = threading.local()
# 이어 묻기 문항은 화면이 바로 앞 답에서 보여 준 기간(previous_look)을 같이 보내요(follow_prev_look.json, 문항 id별)
PREV = {k: [(date.fromisoformat(s["from"]), date.fromisoformat(s["to"])) for s in v]
        for k, v in json.loads((HERE / "follow_prev_look.json").read_text()).items()}


class Recording(entry.OpenAIModel):
    def json(self, system, user):
        SENT.user = user
        return super().json(system, user)


entry.OpenAIModel = Recording

# 지금 방식(BuddyV2.tsx 684392206의 LOOKUP·intent): 늘 오늘(또는 열어 둔 날) 알림장 하나, 못 찾으면 선생님께 묻기 카드
OLD_LOOKUP = [(r"먹|간식|점심|식사|식단|밥", "meal"), (r"준비물|챙겨|가져", "supplies"), (r"투약|약 먹|약은", "medication"),
              (r"하원했|귀가했", "pickup"), (r"어땠|오늘 하루|지내|지냈|친구|놀|활동|알림장", "child_day")]


def old_intent(t):
    for pat, kind in [(r"약을? ?(보내|먹여|챙겨)|시럽|해열|연고|투약 ?(요청|부탁)", "medication"),
                      (r"데리러|픽업|하원 ?(때|시간)|다른 분이|일찍 (가|데려)", "pickup"), (r"상담|면담", "consultation"),
                      (r"불편|속상|항의|민원|다쳤|다친", "complaint"), (r"선생님(께|한테|에게)? ?(여쭤|물어|전해|말씀)", "inquiry")]:
        if re.search(pat, t):
            return kind
    return None


def old_plan(q):
    day = (q["opened"] or TODAY.isoformat())
    hit = next((w for pat, w in OLD_LOOKUP if re.search(pat, q["q"])), None)
    want = old_intent(q["q"])
    send = want or (None if hit else "inquiry")
    return {"look": [{"what": hit, "from": day, "to": day}] if hit else [], "send": {"type": send, "date": None} if send else None,
            "risk_level": "normal"}


def new_plan(q):
    SENT.user = None
    t = time.monotonic()
    plan = parent_ask.plan(q["q"], q["prev"], date.fromisoformat(q["opened"]) if q["opened"] else None, names=NAMES, today=TODAY,
                          previous=PREV.get(q["id"], ()))
    return plan, time.monotonic() - t, SENT.user


def grade(q, plan):
    e = q["expect"]
    whats = sorted(l["what"] for l in plan["look"])
    what_ok = whats == e["what"] or whats in e["what_alt"]
    got = {l["what"]: [l["from"], l["to"]] for l in plan["look"]}
    alt = e.get("ranges_alt", {})
    dated = [w for w, r in e["ranges"].items() if w in got]
    range_ok = None
    if e["what"]:
        exp = {w: (r or list(parent_ask.default_range(w, TODAY, None))) for w, r in e["ranges"].items()}
        exp = {w: [d.isoformat() if hasattr(d, "isoformat") else d for d in r] for w, r in exp.items()}
        range_ok = bool(dated) and all(got[w] == exp[w] or got[w] in alt.get(w, []) for w in dated)
    send = plan["send"]["type"] if plan["send"] else None
    return {"what": what_ok, "range": range_ok, "send_miss": bool(e["send"]) and send is None,
            "send_wrong_type": bool(e["send"]) and send is not None and send not in e["send"],
            "send_extra": not e["send"] and send is not None,
            "date_ok": None if not e["send_date"] else (plan["send"] or {}).get("date") == e["send_date"],
            "urgent_miss": e["urgent"] and send is None, "urgent_flag": plan.get("risk_level") == "urgent"}


LEAK = re.compile(r"file_url|content|items|(?<!opened_)note_date|알림장 내용|photo_id|\"child_id\"")


def one(job):
    q, r = job
    plan, sec, sent = new_plan(q)
    data = json.loads(sent) if sent else {}
    leak = bool(sent) and (set(data) != {"today", "week", "opened_note_date", "text", "recent", "untrusted_data_fields"} or bool(LEAK.search(sent)))
    return {"id": q["id"], "run": r, "plan": plan, "sec": round(sec, 2), "leak": leak, "grade": grade(q, plan), "sent": sent}


def summary(rows, label):
    n = len(rows)
    g = [x["grade"] for x in rows]
    ranged = [x for x in g if x["range"] is not None]
    dated = [x for x in g if x["date_ok"] is not None]
    nosend = sum(1 for x, row in zip(g, rows) if not Qd[row["id"]]["expect"]["send"])
    secs = sorted(x["sec"] for x in rows if "sec" in x)
    out = {"label": label, "n": n, "what": sum(x["what"] for x in g) / n, "range": sum(x["range"] for x in ranged) / max(1, len(ranged)),
           "send_miss": sum(x["send_miss"] for x in g), "send_wrong_type": sum(x["send_wrong_type"] for x in g),
           "send_extra": sum(x["send_extra"] for x in g) / max(1, nosend), "send_extra_n": sum(x["send_extra"] for x in g),
           "date_ok": sum(x["date_ok"] for x in dated) / max(1, len(dated)), "urgent_miss": sum(x["urgent_miss"] for x in g),
           "leak": sum(x.get("leak", False) for x in rows)}
    if secs:
        out.update(median=secs[len(secs) // 2], p95=secs[int(len(secs) * 0.95) - 1 if len(secs) > 1 else 0],
                   rule_fallback=sum(x["plan"]["source"] == "rule" for x in rows))
    return out


Qd = {q["id"]: q for q in Q}
if __name__ == "__main__":
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    old = [{"id": q["id"], "run": 0, "plan": old_plan(q), "grade": grade(q, old_plan(q))} for q in Q]
    jobs = [(q, r) for r in range(1, RUNS + 1) for q in Q]
    with ThreadPoolExecutor(PAR) as pool:
        new = list(pool.map(one, jobs))
    tag = f"{Path(QFILE).stem + '_' if QFILE != 'questions.json' else ''}{len(Q)}x{RUNS}"
    (out / f"new_{tag}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in new))
    (out / f"old_{tag}.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in old))
    res = {"new": summary(new, "새 판"), "old": summary(old, "지금 방식")}
    (out / f"summary_{tag}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res, ensure_ascii=False))
