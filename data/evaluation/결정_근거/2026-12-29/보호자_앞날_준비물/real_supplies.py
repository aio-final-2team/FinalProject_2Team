"""[TEST] 시험용 원의 별빛반 보호자가 보는 진짜 자료로 앞날 준비물을 날마다 10번 찾고, 묻기 계획의 need를 10번씩 본다. DB는 읽기만. python real_supplies.py <결과.jsonl> [횟수] [12/31 횟수]
잴 판을 /after에 두고 시험용 원 DB가 보이는 앱 컨테이너 안에서 돌린다."""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from sqlalchemy import text
sys.path[:0] = ["/after", "/after/apps/api"]
from agents import supplies
from agents.ask import About
from app.core import ai_runs, parent_ask
from app.core.db import transaction
from app.core.qa_orgs import qa_id
from app.mock import seed
from app.modules.documents import ports as documents
from app.modules.orchestration.interfaces import Scope
from app.modules.daily_notes.supplies import build
ai_runs.record = lambda **k: None
OUT, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 10
EMPTY = int(sys.argv[3]) if len(sys.argv) > 3 else N  # 12/31(빈 목록이어야 하는 날)만 따로 늘릴 때
ORG = qa_id("ih", seed.ORG)
DAYS = [date(2027, 1, 4), date(2027, 1, 7), date(2027, 1, 12), date(2027, 1, 29), date(2026, 12, 31)]
ASKS = ["1월 7일 준비물이 뭐예요?", "내일 준비물 뭐예요?", "이번 주 준비물 알려 주세요", "준비물 뭐예요?", "다음 주 월요일 준비물", "금요일에 뭐 챙겨요?"]
def material(day):
    with transaction() as c:
        kid, room, parent = c.execute(text("""SELECT k.id,k.classroom_id,g.user_id FROM children k JOIN child_guardians g ON g.child_id=k.id
            WHERE k.org_id=:o AND k.display_name='하늘' LIMIT 1"""), dict(o=ORG)).one()
        scope = Scope(ORG, room, parent, day, child_id=kid, guardian_id=parent)
        about = About(documents.other_child_names(c, {"org_id": ORG, "child_id": None}))
        return build(day, day, documents.closed_spans(c, ORG), "", documents.note_materials(c, ORG, scope, day)), about
def find(job):
    day, n = job; (m, about), t = material(day), time.time()
    row = dict(kind="supplies", day=str(day), n=n, docs=[d["title"] for d in m["documents"]])
    try: row["result"] = supplies.lines_for(m, about)
    except Exception as e: row["error"] = f"{type(e).__name__}: {e}"[:200]
    return dict(row, sec=round(time.time() - t, 1))
def plan(job):
    q, n = job; t = time.time()
    try: got = parent_ask.plan(q, [], previous=[], today=date(2026, 12, 29))
    except Exception as e: got = f"{type(e).__name__}: {e}"[:200]
    return dict(kind="plan", q=q, n=n, plan=got, sec=round(time.time() - t, 1))
with ThreadPoolExecutor(6) as pool, open(OUT, "w") as f:
    for r in pool.map(lambda j: j[0](j[1]), [(find, (d, n)) for d in DAYS for n in range(EMPTY if d == DAYS[-1] else N)] + [(plan, (q, n)) for q in ASKS for n in range(N)]):
        f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n"); f.flush()
