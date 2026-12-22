"""[TEST] 가상 담임의 거절 이력에서 규칙 제안 여부를 비교해요."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, text
from tools.eval_compare import env

env.configure()
from app.modules.memories import memories as mem

assert (mem.REJECTION_RULE_THRESHOLD, mem.RULE_INPUT_LIMIT, mem.REJECTION_RULE_WINDOW_DAYS) == (3, 10, 90)
themes = [
    ("tone", "인사를 짧게 해 주세요"),
    ("tone", "느낌표를 빼 주세요"),
    ("missing_info", "준비물을 적어 주세요"),
    ("missing_info", "행사 장소를 적어 주세요"),
    ("policy", "원내 공지부터 확인해 주세요"),
]
events = ["소풍", "체험학습", "운동회", "발표회", "산책", "안전 교육", "도서관 견학", "입학식", "졸업식", "급식"]
cases, queries, gates = [], {}, []
engine = create_engine(env._url())
with engine.connect() as conn:
    conn.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    conn.exec_driver_sql("""CREATE TEMP TABLE memories(id serial, org_id int, owner_id int, reason_code text,
        content text, created_at timestamptz, kind text default 'rejection_reason', deleted_at timestamptz)""")
    conn.exec_driver_sql("""CREATE TEMP TABLE memory_rules(id serial, org_id int, owner_id int, reason_code text,
        status text, decided_at timestamptz)""")
    for n in (1, 2, 3, 4, 5, 10):
        for permanent in (False, True):
            for j, (reason, wish) in enumerate(themes):
                owner = len(cases)+1
                texts = [
                    f"{events[i]} 안내도 앞으로 항상 {wish}." if permanent else
                    f"이번 {events[i]} 안내에만 {themes[(j+i)%5][1]}."
                    for i in range(n)]
                cases.append(dict(id=owner, reason=reason, permanent=permanent, texts=texts))
                user = SimpleNamespace(id=owner, org_id=1)
                conn.execute(text("""INSERT INTO memory_rules(org_id,owner_id,reason_code,status,decided_at)
                    VALUES(1,:owner,:code,'off',now()-interval '15 days')"""), dict(owner=owner, code=reason))
                conn.execute(text("""INSERT INTO memories(org_id,owner_id,reason_code,content,created_at)
                    VALUES(1,:owner,:code,:msg,now()-make_interval(days => :age))"""),
                    [dict(owner=owner, code=reason, msg=t, age=i+1) for i,t in enumerate(texts)]
                    + [dict(owner=owner, code=reason, msg="끄기 전 글", age=16)])
                for limit in (1, 3, 5):
                    with patch.object(mem, "REJECTION_RULE_THRESHOLD", limit):
                        got = mem._rule_texts(conn, user, reason)
                    assert got == (texts if n >= limit else None)
                    for cap in (5, 10):
                        key = (reason, tuple(got[:cap])) if got else None
                        if key:
                            queries.setdefault(key, (len(queries)+1, got, cap))
                        gates.append(dict(id=owner, limit=limit, cap=cap, permanent=permanent,
                                          query=queries[key][0] if key else None))
    conn.rollback()
engine.dispose()
assert len(cases) == 60 and len(gates) == 360 and len(queries)*3 <= 300
path = Path(__file__).with_name("results.json")
real = bool(os.getenv("OPENAI_API_KEY"))
print("[TEST] histories", len(cases), "distinct inputs", len(queries), "live", real, flush=True)
model = mem.OpenAIModel
def ask(job):
    rep, (reason, messages), (qid, texts, cap) = job
    assert tuple(texts[:cap]) == messages and mem.RULE_INPUT_LIMIT == cap
    try:
        result = mem.suggest_rule(reason, texts, [])
        return dict(repeat=rep, query=qid, proposal=result)
    except Exception as exc:
        return dict(repeat=rep, query=qid, error=type(exc).__name__, proposal=mem._fallback_rule(reason))

calls = []
if real:
    for cap in (5, 10):
        jobs = [(r,k,q) for r in (1,2,3) for k,q in queries.items() if q[2] == cap]
        if not jobs:
            continue
        with patch.object(mem, "RULE_INPUT_LIMIT", cap), patch.object(mem, "OpenAIModel", lambda role: model(role, retry_delays=())), ThreadPoolExecutor(4) as pool:
            first = ask(jobs[0])
            print("[TEST] first", first.get("error","ok"), flush=True)
            if first.get("error") and not calls:
                calls.append(first)
                real = False
                break
            calls.append(first)
            for item in pool.map(ask, jobs[1:]):
                calls.append(item)
                if len(calls)%25 == 0:
                    print("[TEST] calls", len(calls), flush=True)
answers = {(r["repeat"],r["query"]): r["proposal"] for r in calls}
summary = []
for mode in (["live","fallback"] if real else ["fallback"]):
    for limit in (1,3,5):
        for cap in (5,10):
            group = [g for g in gates if (g["limit"],g["cap"]) == (limit,cap)]
            for rep in (1,2,3):
                def proposed(g):
                    if g["query"] is None:
                        return False
                    if mode == "live":
                        return answers[rep,g["query"]] is not None
                    return mem._fallback_rule(cases[g["id"]-1]["reason"]) is not None
                fp = sum(proposed(g) for g in group if not g["permanent"])
                fn = sum(not proposed(g) for g in group if g["permanent"])
                summary.append(dict(mode=mode, limit=limit, cap=cap, repeat=rep,
                                    false_proposals=fp, missed=fn, proposals=30-fn+fp))
path.write_text(json.dumps(dict(commit="ad2958df", summary=summary, cases=cases, gates=gates,
    queries=[dict(query=q[0],reason=k[0],texts=k[1]) for k,q in queries.items()], calls=calls),
    ensure_ascii=False, indent=2)+"\n")
print("[TEST]", [(s["mode"],s["limit"],s["cap"],s["false_proposals"],s["missed"]) for s in summary])
