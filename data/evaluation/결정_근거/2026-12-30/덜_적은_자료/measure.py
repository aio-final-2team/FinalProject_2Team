"""[TEST] 답 쓰는 AI·검사 AI가 '덜 적음'과 '정말 다름'을 가르나. python measure.py <저장소> <결과.jsonl> <번수> [문항 id…]. AI는 실제로 불러요."""
import sys, os, json, time
from datetime import date
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
repo, out, times = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), int(sys.argv[3]); ids = sys.argv[4:]
os.chdir(repo); sys.path[:0] = [repo+"/apps/api", repo]
os.environ.update(LANGSMITH_TRACING="false", JWT_SECRET="test"*10, APP_ENV="test", DATA_BACKEND="mock")
from agents.graphs import answer as g
from agents.ask import Door, About
from app.core.staff_ask import STAFF_RULES
cases = json.load(open(HERE + "/cases.json"))
cases = [c for c in cases if not ids or c["id"] in ids]
def one(job):
    turn, who, c = job
    chunks = [{"chunk_id": i+1, "document_id": f"d{i+1}", "title": t, "location": "본문", "content": b, "score": 1.0-i*.1, "effective_from": c.get("from","2027-01-04"), "doc_type": "notice"} for i,(t,b) in enumerate(c["docs"])]
    kw = dict(memories=STAFF_RULES, who={"role": "교직원"}, explain_conflict=True, tell_rest=True) if who == "교직원" else dict(who={"role": "보호자"}, reply_card=True)
    s = time.monotonic()
    try: d = g.write_answer(c["q"], chunks, Door("답 쓰기", About(())), Door("답 검사", About(())), today=date(2026,12,30), **kw)
    except Exception as e: d = {"text": "", "error": repr(e)[:300]}
    text = d.get("text") or ""; ok_check = (d.get("check_result") or {}).get("passed")
    # 보호자 문의에서 서로 다르면 답은 비우고 선생님 메모로 넘어가는 게 맞다
    say = text if who == "교직원" else text + " " + (d.get("teacher_note") or "") + " " + (d.get("conflict_text") or "")
    if c["kind"] == "덜 적음": ok = not d.get("conflict") and bool(ok_check) and all(any(w in text for w in g_) for g_ in c["has"])
    else: ok = bool(d.get("conflict")) and all(any(w in say for w in g_) for g_ in c["both"]) and (who != "교직원" or bool(ok_check))
    return {"id": c["id"], "kind": c["kind"], "who": who, "turn": turn, "ok": ok, "sec": round(time.monotonic()-s,1), "conflict": d.get("conflict"), "passed": ok_check, "issues": (d.get("check_result") or {}).get("issues"), "text": text, "note": d.get("teacher_note"), "ctext": d.get("conflict_text"), "trace": d.get("trace"), "error": d.get("error")}
jobs = [(t,w,c) for t in range(times) for w in ("교직원","보호자") for c in cases]
with ThreadPoolExecutor(6) as p: rows = list(p.map(one, jobs))
open(out, "w").write("\n".join(json.dumps(r,ensure_ascii=False,default=str) for r in rows)+"\n")
from collections import Counter
print("[TEST]", repo.split("/")[-1]); 
for w in ("교직원","보호자"):
    for k in ("덜 적음","정말 다름"):
        rs=[r for r in rows if r["who"]==w and r["kind"]==k]
        print(w,k,sum(r["ok"] for r in rs),"/",len(rs),"충돌로 봄",sum(bool(r["conflict"]) for r in rs), dict(Counter(r["id"] for r in rs if not r["ok"])))
print("오류",sum(bool(r["error"]) for r in rows), next((r["error"] for r in rows if r["error"]),""))
