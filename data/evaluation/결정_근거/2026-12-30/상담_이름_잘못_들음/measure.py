"""[TEST] 아이 이름을 잘못 들은 받아쓰기로 상담 요약을 재요: measure.py <저장소> <결과.json> (실제 AI, 38번)"""
import sys,os,json
from pathlib import Path; from datetime import date; from concurrent.futures import ThreadPoolExecutor
R,out=sys.argv[1:]; sys.path[:0]=[R,R+'/apps/api']; os.chdir(R)
os.environ.setdefault('LLM_MODEL_DEFAULT','gpt-6-luna')
from agents import consultations as c
T={k:(Path(__file__).resolve().parent/f'raw/받아쓴_글_{k[-1]}.txt').read_text() for k in('l01','l02','l03')}
C=[('윤아로 들림',T['l01'],'유나',10),('노아로 들림',T['l02'].replace('로아','노아'),'로아',6),('시후로 들림',T['l03'].replace('시우','시후'),'시우',6),
   ('이름 맞음 로아',T['l02'],'로아',3),('이름 맞음 시우',T['l03'],'시우',3),('다른 아이 녹음(로아→시우)',T['l02'],'시우',5),('다른 아이 녹음(시우→바다)',T['l03'],'바다',5)]
def one(x):
    name,t,child,i=x
    for n in range(2):
        try:
            r=c.summarize(t,stub=False,day=date(2026,12,10),who=dict(child=child,classroom='별빛반',age_group=5,event_day=date(2026,12,10)))
            return dict(case=name,child=child,i=i,out=r if isinstance(r,dict) else json.loads(r))
        except Exception as e: err=repr(e)[:200]
    return dict(case=name,child=child,i=i,error=err)
rows=list(ThreadPoolExecutor(6).map(one,[(n,t,ch,i) for n,t,ch,k in C for i in range(k)]))
Path(out).write_text(json.dumps(rows,ensure_ascii=False,indent=1))
for n,_,ch,k in C:
    r=[x for x in rows if x['case']==n]; full=sum(len(x.get('out',{}).get('agreed_actions',[]))>=2 for x in r); nm=sum(ch in x.get('out',{}).get('summary','') for x in r)
    print('[TEST]',n,'| 회수',len(r),'| 내용이 채워짐',full,'| 카드 이름으로 적힘',nm,'| 실패',sum('error' in x for x in r))
