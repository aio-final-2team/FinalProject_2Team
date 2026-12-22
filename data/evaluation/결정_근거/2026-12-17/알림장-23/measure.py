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


def test_tool_retry(monkeypatch):
 from agents.graphs import day_close as d
 from langgraph.checkpoint.memory import MemorySaver
 cases=[];original=d._handle_failure
 for cap in (0,1,2):
  handler=original if cap==1 else variant(original,'< 1:',f'< {cap}:')
  monkeypatch.setattr(d,'_handle_failure',handler)
  for tool in ('suggest_activities','start_drafts','regenerate_drafts'):
   for scenario,code,failures in [('once','SAVE_FAILED',1),('twice','UPSTREAM_UNAVAILABLE',2),('permanent','INVALID',10),('lost_ack','UPSTREAM_UNAVAILABLE',1)]:
    for repeat in range(5):
     class Tools(d.FixtureDayCloseToolbox):
      def __init__(self):
       super().__init__('[TEST] 반','2026-12-17','[TEST] 교사',photos=1,children=1,draft_exists=tool=='regenerate_drafts',draft_states={'draft':1} if tool=='regenerate_drafts' else {},draft_failed=1 if tool=='regenerate_drafts' else 0)
       self.attempts=0;self.effects=0
      def call(self,name,**kwargs):
       if name==tool:
        self.attempts+=1
        if self.attempts<=failures:
         if scenario=='lost_ack':self.effects+=1;self._run(name,kwargs.get('activity_items'))
         return self._failure(code,'[TEST] 가상 오류')
        self.effects+=1
       return super().call(name,**kwargs)
     tools=Tools();graph=d.build_graph(MemorySaver(),tools,None,mode='fixed');result=d.start(graph,tools.classroom_id,tools.date)
     for _ in range(8):
      if result['status']=='waiting':result=d.advance(graph,tools.classroom_id,tools.date)
      elif result.get('stop')=='activities' and tool=='start_drafts':result=d.resume(graph,tools.classroom_id,tools.date,{'stop':'activities','activity_items':['[TEST] 확정 활동']})
      else:break
      if tools.attempts>failures or (tools.attempts and tools.attempts>=cap+1):break
     state=graph.get_state(d._config(tools.classroom_id,tools.date)).values
     blocked=tool in state.get('blocked',[]);completed=tools.attempts>failures
     assert tools.attempts<=cap+1 if code in d.RETRYABLE_CODES else tools.attempts==1
     cases.append(dict(cap=cap,tool=tool,scenario=scenario,repeat=repeat+1,attempts=tools.attempts,completed=completed,effects=tools.effects,duplicates=max(0,tools.effects-1),blocked=blocked,review_items=list(state.get('review_items',[]))))
 save('알림장-23',cases,{str(cap):dict(cases=len(g:=[c for c in cases if c['cap']==cap]),completed=sum(c['completed'] for c in g),duplicates=sum(c['duplicates'] for c in g),blocked=sum(c['blocked'] for c in g),attempts=sum(c['attempts'] for c in g)) for cap in (0,1,2)},limits='실패 횟수와 저장 뒤 응답 유실을 정한 가상 분포예요. 실제 장애율이나 저장의 중복 방지는 재지 않았어요.')
