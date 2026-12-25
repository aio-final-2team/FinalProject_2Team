"""[TEST] B 케어 날짜·두 아이·섞인 글 재기. 실제 접수 AI 길을 DB 없이 탄다(A 감독 분류 → mixed_items → care_read).
쓰는 법: run_eval.py <저장소 폴더> <판이름> <반복수> [id...] (모델 주소·열쇠는 환경 변수로)"""
import json, os, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import date, datetime
from types import SimpleNamespace

root, label, reps = sys.argv[1], sys.argv[2], int(sys.argv[3])
only = set(sys.argv[4:])
sys.path[:0] = [root, os.path.join(root, "apps/api")]
os.environ.setdefault("LLM_MODEL_SUPERVISOR", "gpt-6-luna")
from agents.ask import About, Door
from app.modules.orchestration import entry
from app.modules.requests import supervisor, care_read
from app.modules.requests.requests import mixed_items
from app.core.memory_context import dialogue_window
from agents.graphs.role_tools import SourceClassifier
from agents.situation import pick

KIDS, SIB, OTHER, ROOM = "아라", "새봄", "하늘", "햇살반"
cases = json.load(open(HERE / "cases.json"))
NEW = hasattr(care_read, "reading_about")


def planner_for(kind, body, today):
    target = {"child_id": "c-ara", "child_name": KIDS}
    model = supervisor.SupervisorModel(None, [SIB, OTHER], target=target, classroom=ROOM)
    ev = SimpleNamespace(request_type=kind, org_id=None)
    fake = SimpleNamespace(event=ev, plan=None, body=body)
    entry.audit.incident_run = lambda *a, **k: nullcontext()
    entry.supervisor.request_model = lambda e: model
    runner = SimpleNamespace(json=lambda s, u: entry._Run.json(fake, s, u))
    return SourceClassifier(runner, kind, today) if kind in ("medication", *supervisor.RISK_TYPES) else runner


def care_read_one(kind, body, sent):
    detail = {"care_date_source": None} if NEW else {}
    fields = care_read.empty_fields(kind, detail)
    if NEW:
        about = About([OTHER], (KIDS, ROOM, KIDS, SIB))
        return care_read.propose(kind, body, fields, Door("투약·귀가 읽기", about), sent=sent, children=[KIDS, SIB])
    return care_read.propose(kind, body, fields, Door("투약·귀가 읽기", About([OTHER, SIB], (KIDS, ROOM))))


def one(case):
    sent_at = datetime.fromisoformat(case["sent_at"]); sent = sent_at.date()
    kind, body = case["kind"], case["body"]
    out = {"id": case["id"], "care": [], "other_child": False, "error": None}
    try:
        jobs = []  # (type, body piece)
        if kind in ("medication", "pickup"):
            jobs.append((kind, body))
        who = {"role": "학부모(이 요청을 낸 보호자)", "today": sent, "child": KIDS, "classroom": ROOM, "age_group": 4}
        if kind in ("medication", "pickup"):
            who = pick("classify_care", who)
        proposal = supervisor.classify_request(kind, dialogue_window(supervisor.safe_body(body))[1],
                                               planner_for(kind, body, sent), sent, who)
        whole, pieces = mixed_items(kind, body, proposal)
        for job, (a, b), fields in pieces:
            if job in ("medication", "pickup") and job != kind:
                jobs.append((job, body[a:b]))
        out["pieces"] = [(job, body[a:b]) for job, (a, b), _ in pieces]
        out["items"] = [(p.get("work_type"), p.get("quote")) for p in proposal.get("items") or [] if isinstance(p, dict)]
        for job, text in jobs:
            values = care_read_one(job, text, sent)
            day = values.get("care_date")
            out["care"].append({"type": job, "child": "self", "date": "check" if day == "check" else str(day) if day else str(sent),
                                "fields": {k: v for k, v in values.items() if k in care_read.READABLE[job]}})
            for name in values.get("for_children") or ():
                out["care"].append({"type": job, "child": "sibling" if name == SIB else name,
                                    "date": "check" if day == "check" else str(day) if day else str(sent)})
            out["other_child"] |= bool(values.get("other_child"))
    except Exception as error:
        out["error"] = f"{type(error).__name__}"
    return out


todo = [c for c in cases if not only or c["id"] in only]
results = []
t0 = time.time()
with ThreadPoolExecutor(max_workers=6) as pool:
    for r in range(reps):
        for res in pool.map(one, todo):
            res["rep"] = r
            results.append(res)
path = HERE / f"raw_{label}.jsonl"
with open(path, "w") as f:
    for res in results:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
print(path.name, len(results), f"{time.time()-t0:.0f}s", sum(1 for r in results if r["error"]), "errors")
