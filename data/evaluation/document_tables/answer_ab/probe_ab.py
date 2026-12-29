"""[TEST] 같은 학부모 질문을 옛 글·새 글 조각으로 답하게 해 답이 달라지는지 봐요. api2 이미지 안에서 돌려요."""
import json, os, sys, threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

os.environ["LANGSMITH_TRACING"] = "false"
import app.core.ai_runs as runs  # noqa: E402
runs.record = lambda **kw: None
from agents.ask import Door, NO_PERSON  # noqa: E402
from agents.graphs.answer import write_answer  # noqa: E402

chunks = json.load(open("/probe/chunks.json"))
TITLES = {"fee": "2027학년도 원비 안내", "bus": "2027년 1월 통학버스 시간표", "menu": "2026-10 식단표", "plan": "별빛반 1월 첫째 주 활동 계획"}
TODAY = {"fee": date(2026, 12, 28), "bus": date(2026, 12, 28), "menu": date(2026, 10, 5), "plan": date(2027, 1, 4)}
QUESTIONS = [("plan", "목요일 준비물이 뭐예요?", [("운동화",), ("물병",)]),
             ("plan", "수요일 오전에는 뭐 해요?", [("눈사람",)]),
             ("plan", "1월 7일 오후에는 무슨 활동을 해요?", [("숲",)])]
if os.environ.get("ALL"):
    QUESTIONS = [("fee", "햇님반 특별활동비 한 달에 얼마예요?", [("52,000",)]),
                 ("bus", "새솔초등학교 앞에서 등원 버스 몇 시에 타요?", [("8:50", "8시 50분")])] + QUESTIONS
lock, results = threading.Lock(), []


def one(job):
    (key, question, want), tag, run = job
    candidates = [{"chunk_id": f"{key}-{tag}-{i}", "document_title": TITLES[key], "location": "본문",
                   "effective_from": TODAY[key].isoformat(), "content": c, "score": 1.0} for i, c in enumerate(chunks[f"{key}_{tag}"])]
    try:
        out = write_answer(question, candidates, Door("답 쓰기", NO_PERSON), Door("답 검사", NO_PERSON), today=TODAY[key])
        text = out.get("text") or out.get("answer") or json.dumps(out, ensure_ascii=False)[:400]
        err = None
    except Exception as e:  # noqa: BLE001
        out, text, err = None, "", f"{type(e).__name__}: {str(e)[:200]}"
    with lock:
        results.append(dict(key=key, question=question, tag=tag, run=run, want=want, text=text,
                            right=all(any(w in text for w in group) for group in want), error=err,
                            no_evidence=(out or {}).get("no_evidence")))
        print(len(results), key, tag, run, err or ("ok" if all(any(w in text for w in g) for g in want) else "MISS"), flush=True)


jobs = [(q, tag, run) for run in range(3) for q in QUESTIONS for tag in ("old", "new")]
with ThreadPoolExecutor(4) as pool:
    list(pool.map(one, jobs))
json.dump(results, open("/probe/out_plan.json", "w"), ensure_ascii=False, indent=1)
