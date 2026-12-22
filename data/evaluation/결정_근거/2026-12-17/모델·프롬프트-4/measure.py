"""[TEST] 같은 문의 묶음을 기본 순서와 도구 선택 대역으로 처리해요."""
import inspect
import itertools
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace as Obj
from uuid import UUID

import tiktoken

from agents.graphs import role_worker as worker
from app.modules.orchestration.interfaces import CardDraft, Incident, RoleResult, Scope, WorkItem
from app.modules.requests.supervisor import classify_items

enc = tiktoken.get_encoding("o200k_base")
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
    new = {"linear8":"iter(range(1, 8 * len(assignments) + 1))",
           "linear16":"iter(range(1, 16 * len(assignments) + 1))",
           "double":"iter(range(1, min(48, 16 * len(assignments)) + 1))",
           "free":"itertools.count(1)"}[cap]
    assert src.count(old) == 1
    namespace = dict(vars(worker), itertools=itertools)
    exec(src.replace(old, new), namespace)
    return namespace["run_worker"]


class Selector:
    def __init__(self, errors):
        self.errors = errors
        self.steps = self.input_tokens = self.output_tokens = 0

    def json(self, system, user):
        self.steps += 1
        data = json.loads(user)
        assert len(data["history"]) <= self.errors
        if data["history"]:
            assert data["history"][-1]["result"] == {"error":"PermissionError"}
        action = dict(tool="photo_results" if len(data["history"]) < self.errors else "draft_answer", args={})
        self.input_tokens += len(enc.encode(system)) + len(enc.encode(user))
        self.output_tokens += len(enc.encode(json.dumps(action, ensure_ascii=False)))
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
    budget = dict(linear8=8*n, linear16=16*n, current=min(24,8*n), double=min(48,16*n), free=None)[cap]
    used = selector.steps if errors >= 0 else done
    return dict(cap=cap, n=n, offset=offset, errors=errors, repeat=repeat, budget=budget, steps=used,
                hit=used == budget, complete=done == n, items_done=done, input_tokens=selector.input_tokens,
                output_tokens=selector.output_tokens)


rows, summary = [], []
for cap in ["current","linear8","double","linear16","free"]:
    run = variant(cap)
    for repeat in [1,2]:
        for offset, error_count in enumerate([0,2,3,5,7,9]):
            for n in range(2,7):
                for errors in [-1,error_count]:
                    rows.append(trial(run,cap,n,errors,repeat,offset))
    for mode in ["default","selector"]:
        batch = [r for r in rows if r["cap"] == cap and (r["errors"] < 0) == (mode == "default")]
        summary.append(dict(cap=cap, mode=mode, cases=len(batch), blocked=sum(not r["complete"] for r in batch),
                            **{k:sum(r[k] for r in batch) for k in
                               ("complete","hit","steps","items_done","input_tokens","output_tokens")}))
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2)+"\n")
print("[TEST]", summary)
