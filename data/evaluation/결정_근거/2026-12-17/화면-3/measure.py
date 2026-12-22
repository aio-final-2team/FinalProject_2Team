"""[TEST] 결정별 작은 측정. 모델·외부 전송 없이 실행해요."""
import inspect,json,os,textwrap
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi import BackgroundTasks
from sqlalchemy import text
from tests.conftest import db_engine,alembic_config,seeded_db
from app.mock import seed
from app.core.schedule import KST

OUT=Path(os.environ.get('P1N4_OUT',Path(__file__).parent))
def save(rid,cases,summary,**extra):
 p=OUT if OUT.name==rid else OUT/rid;p.mkdir(parents=True,exist_ok=True)
 (p/'results.json').write_text(json.dumps(dict(commit='ad2958df',model_calls=0,cases=cases,summary=summary,**extra),ensure_ascii=False,indent=2,default=str)+'\n')
 print('[TEST]',rid,summary)

def variant(fn,old,new):
 src=textwrap.dedent(inspect.getsource(fn));assert old in src
 ns=dict(fn.__globals__);exec(src.replace(old,new),ns);return ns[fn.__name__]

def content(value):return {'items':[dict(key='child',label='아이 메모',value=value,source={'type':'teacher_input'})]}

def insert_note(conn,day,status='draft'):
 iid=conn.scalar(text("""INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,activities,supplies,author_id,child_memos)
 VALUES (:org,:room,:day,'[TEST] 놀이','',:actor,'[]') RETURNING id"""),dict(org=seed.ORG,room=seed.CLASS_STAR,day=day,actor=seed.TEACHER))
 nid=conn.scalar(text("""INSERT INTO daily_notes(org_id,input_id,child_id,note_date,status,content)
 VALUES (:org,:iid,:child,:day,:status,CAST(:body AS jsonb)) RETURNING id"""),dict(org=seed.ORG,iid=iid,child=seed.CHILD,day=day,status=status,body=json.dumps(content('[TEST] 시작'))))
 return iid,nid


def test_progress_poll(monkeypatch):
 import anyio
 from contextlib import contextmanager
 from app.modules.requests import streams
 cases=[];clock=[0.0];reads=[0];events=[]
 class Result:
  def mappings(self):return self
  def all(self):return [r for r in events if r['id']>cursor[0] and r['time']<=clock[0]]
 class Connection:
  def execute(self,sql,args):reads[0]+=1;cursor[0]=args['cursor'];return Result()
 @contextmanager
 def tx():yield Connection()
 def req(*a,**kw):return dict(type='inquiry',status='done' if clock[0]>=finish[0] else 'received')
 async def sleep(seconds):clock[0]+=seconds
 monkeypatch.setattr(streams,'transaction',tx);monkeypatch.setattr(streams.scope,'request_in_scope',req)
 monkeypatch.setattr(streams.time,'monotonic',lambda:clock[0]);monkeypatch.setattr(streams.anyio,'sleep',sleep)
 async def sync(fn,*a):return fn(*a)
 monkeypatch.setattr(streams.anyio.to_thread,'run_sync',sync)
 for interval in (.25,1.0):
  monkeypatch.setattr(streams,'POLL_SECONDS',interval)
  for client in range(20):
   clock[0]=0;reads[0]=0;cursor=[0];finish=[2.0+client*.03]
   events=[dict(id=i+1,action=action,card_id=None,agent_name='checker' if action=='checked' else 'agent',to_status='received',created_at=f'[TEST] {i}',hold_id=None,time=(i+1)*.37+client*.01) for i,action in enumerate(('created','classified','drafted','checked'))]
   response=streams.stream_request(SimpleNamespace(org_id=seed.ORG),uuid4())
   async def collect():
    out=[]
    async for chunk in response.body_iterator:out.append(dict(at=clock[0],wire=chunk))
    return out
   out=anyio.run(collect);stages=[c for c in out if 'event: stage' in c['wire']]
   latencies=[c['at']-events[i]['time'] for i,c in enumerate(stages)]
   assert len(stages)==4 and all(-1e-9<=x<=interval+1e-9 for x in latencies)
   assert all(set(json.loads(c['wire'].split('data: ')[1]))=={'stage','at'} for c in stages)
   cases.append(dict(interval=interval,client=client+1,reads=reads[0],event_sql_per_read=1,estimated_scope_sql_per_read=2,estimated_initial_scope_sql=2,queries=reads[0]*3+2,latencies=latencies,emitted=out))
 save('화면-3',cases,{str(interval):dict(connections=20,queries=sum(c['queries'] for c in cases if c['interval']==interval),mean_delay=sum(x for c in cases if c['interval']==interval for x in c['latencies'])/80,max_delay=max(x for c in cases if c['interval']==interval for x in c['latencies'])) for interval in (.25,1.0)},limits='도착 시각·가상 시계·DB 반환을 지정했어요. 아이가 있는 보호자 요청의 범위 조회 2문장과 이벤트 조회 1문장으로 총 SQL 수를 계산했으며 실제 DB SQL 계측은 아니에요. 20연결을 순서대로 실행했고 실제 동시 접속 부하·DB 처리시간은 재지 않았어요.')
