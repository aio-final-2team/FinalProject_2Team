"""[TEST] 같은 문의 묶음을 기본 순서와 도구 선택 대역으로 처리해요."""
import inspect
import itertools
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace as Obj
from uuid import UUID


from agents.graphs import role_worker as worker
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, Scope, WorkItem
from app.modules.requests.supervisor import classify_items

key = UUID(int=1)
scope = Scope(key, key, key, date(2026,12,17), key, key, key)
event = Incident(key, key, "request", key, 1, "inquiry", scope, "[TEST]")
questions = ["준비물은?", "출발 시각은?", "물통은 필요한가요?", "점심 메뉴는?", "복장은?", "장소는?"]


def draft(event, item, sources):
    return RoleResult(item, (CardDraft("reply_draft", "inquiry", {"text":"[TEST]"}),))


def variant(cap):
    if cap == "current":
        return worker.run_worker
    # 반복 범위 한 줄만 메모리에서 교체해요.
    src = inspect.getsource(worker.run_worker)
    old = "iter(range(1, min(24, 8 * len(assignments)) + 1))"
    new = "iter(range(1, 9))"
    assert src.count(old) == 1
    namespace = dict(vars(worker), itertools=itertools)
    exec(src.replace(old, new), namespace)
    return namespace["run_worker"]


class Selector:
    def __init__(self, errors):
        self.errors = errors
        self.steps = 0

    def json(self, system, user):
        self.steps += 1
        data = json.loads(user)
        assert len(data["history"]) <= self.errors
        if data["history"]:
            assert data["history"][-1]["result"] == {"error":"PermissionError"}
        action = dict(tool="photo_results" if len(data["history"]) < self.errors else "draft_answer", args={})
        return action


def trial(run, cap, n, errors, repeat, offset):
    body = "[TEST] " + " ".join((questions[offset:]+questions[:offset])[:n])
    _, pieces = classify_items("inquiry", body, None)
    batch = [(WorkItem(i, job, span), body[slice(*span)], fields)
             for i, (job, span, fields) in enumerate(pieces, 1)]
    assert len(batch) == n
    selector = Selector(errors)
    result = list(run(Obj(reply=Obj(draft_answer=draft)), event, batch, {}, selector if errors >= 0 else None))
    done = sum(bool(r.cards) for r in result)
    assert done + sum(bool(r.reports) for r in result) == n
    budget = 8 if cap=="fixed8" else min(24,8*n)
    used = selector.steps if errors >= 0 else done
    return dict(cap=cap, n=n, offset=offset, errors=errors, repeat=repeat, budget=budget, steps=used,
                hit=used == budget, complete=done == n, items_done=done)


from tools.eval_compare.dedupe import normalize, inspect_cases, FIELDS
import re


def expected(c):
    cards = sorted((r["kind"],r.get("count",1),str(r.get("purpose"))) for r in c["expected_cards"])
    return [cards,c["expect_hold"],c["expect_escalate"],c.get("fail_tool")]


def grams(c):
    s = normalize(" ".join(e["body"] for e in c["event"]))
    return s,{s[i:i+3] for i in range(len(s)-2)}


folder = Path("data/evaluation/agent_compare/2026-12-16-150")
cases = [c for c in json.loads((folder/"cases.json").read_text()) if c["category"]!="시연"]
assert len(cases)==150
texts = {c["id"]:grams(c) for c in cases}
pairs = []
for left,right in itertools.combinations(cases,2):
    if expected(left)==expected(right):
        continue
    x,y = left["id"],right["id"]
    a,l = texts[x]
    b,r = texts[y]
    score = len(l&r)/(len(l|r) or 1)
    diff = sum(left["signature"][f]!=right["signature"][f] for f in FIELDS)
    pairs.append(dict(x=x,y=y,score=score,same=a==b,diff=diff,expected=[expected(left),expected(right)]))
pairs = sorted(pairs,key=lambda p:(-p["score"],p["x"],p["y"]))[:100]
assert len(pairs)==100
rejects = {frozenset(ids) for level,ids,why in inspect_cases(cases) if level=="탈락" and len(ids)==2}
for p in pairs:
    assert (frozenset((p["x"],p["y"])) in rejects)==(p["score"]>=.65 or p["same"] or p["diff"]<2)
thresholds = {}
for cutoff in (.5,.65,.8):
    thresholds[cutoff] = dict(text=sum(p["same"] or p["score"]>=cutoff for p in pairs),
                              combined=sum(p["diff"]<2 or p["same"] or p["score"]>=cutoff for p in pairs))
doc = Path("Docs/Step3/에이전트_구조_비교/결과_보고.md").read_text().splitlines()
numbers = re.findall(r"([0-9,]+)줄 · 전용 테스트 (\d+)개",doc[98])
assert len(numbers)==2 and "2,900줄" in doc[109] and "36개" in doc[109]
size = {d:dict(lines=int(n.replace(",","")),tests=int(t),lines_left=2900-int(n.replace(",","")),tests_left=36-int(t))
        for d,(n,t) in zip("AB",numbers)}
rows,steps = [],[]
for cap in ("fixed8","current"):
    run = variant(cap)
    for repeat in (1,2):
        for offset,errors in enumerate((0,2,3,5,7,9)):
            for n in range(2,7):
                for num in (-1,errors):
                    rows.append(trial(run,cap,n,num,repeat,offset))
    for mode in ("default","selector"):
        part = [r for r in rows if r["cap"]==cap and (r["errors"]<0)==(mode=="default")]
        steps.append(dict(cap=cap,mode=mode,cases=len(part),incomplete=sum(not r["complete"] for r in part),
                          missing=sum(r["n"]-r["items_done"] for r in part),items=sum(r["n"] for r in part),
                          hit=sum(r["hit"] for r in part)))
summary = dict(thresholds=thresholds,size=size,steps=steps)
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df",summary=summary,pairs=pairs,cases=rows),ensure_ascii=False,indent=2)+"\n")
print("[TEST]",summary)
