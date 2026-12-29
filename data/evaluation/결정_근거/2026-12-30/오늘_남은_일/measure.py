"""[TEST] 'AI에게 묻기'가 어느 업무 카드를 여는지 실제 AI로 세요. 저장소 루트에서 PYTHONPATH=apps/api:. 로 돌려요.

python measure.py <판 이름> <반복> <결과.jsonl> [질문 하나만 재면 1]"""
import json, sys, collections
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace
import app.api.routes.staff_ask  # noqa: F401
from app.core import staff_ask as S
from app.core.schedule import KST
C=[("오늘 남은 일을 보여 주세요",{"left"},set()),("오늘 내가 할 일 뭐 남았어?",{"left"},set()),("오늘 해야 할 일 정리해 줘",{"left"},set()),
   ("지금 급한 거 있어?",{"left"},set()),("답장 기다리는 글 있어?",{"left"},set()),
   ("오늘 원 행사 뭐 있어?",{"today"},{"left"}),("오늘 일정 알려 줘",{"today"},set()),("오늘 쉬는 날이야?",{"today"},{"left"}),
   ("오늘 우리 반 투약·하원 요청은?",{"care"},{"left"}),("알림장 어디까지 됐어?",{"notes"},{"today"}),("상담 요청 온 거 있어?",{"consult"},{"today"}),
   ("알레르기 있는 아이 누구야?",{"allergy"},{"left"})]
C=C[:1] if len(sys.argv)>4 else C
def one(job):
    i,(q,must,no)=job; user=SimpleNamespace(role="teacher",id=None,org_id=None)
    offers=S.staff_offers(user,q,datetime.now(KST).date(),lambda a,b:[],lambda *a,**k:[])
    from agents.ask import About, Door
    from agents.graphs import answer as graph
    b=StaffBox(lambda kind,query:[],offers,tuple(S.STAFF_TASKS)); about=About(())
    try:
        graph.draft_answer(q,lambda kind,query:[],writer=S.MaskedModel(Door("답 쓰기",about)),checker=S.MaskedModel(Door("답 검사",about)),gather_model=Door("자료 찾기",about),
            gather_tools=b,memories=S.STAFF_RULES,who={"role":"교직원"},explain_conflict=True,tell_rest=True)
    except Exception as e: return dict(q=q,err=type(e).__name__+str(e)[:80],ok=None,opened=sorted(b.opened))
    return dict(q=q,opened=sorted(b.opened),ok=must<=b.opened and not (no&b.opened))
from app.modules.documents.tools import StaffToolbox as StaffBox
jobs=[(i,c) for i in range(int(sys.argv[2])) for c in C]
with ThreadPoolExecutor(3) as p: rows=list(p.map(one,jobs))
open(sys.argv[3],"w").write("".join(json.dumps(dict(r,version=sys.argv[1]),ensure_ascii=False)+"\n" for r in rows))
for q,*_ in C:
    m=[r for r in rows if r["q"]==q]; print("[TEST]",sys.argv[1],q,sum(r["ok"] is True for r in m),"/",len(m),dict(collections.Counter(",".join(r["opened"])+(" "+r.get("err","")) for r in m)),flush=True)
