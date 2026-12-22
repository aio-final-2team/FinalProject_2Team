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


def test_version_pairs(seeded_db):
 from app.core import users
 from app.core.errors import ApiError
 from app.modules.daily_notes import notes
 from app.api.schemas.actions import NotePatchIn
 user=users.get_user(seed.TEACHER);cases=[]
 for supplied in (True,False):
  for i in range(20):
   day=datetime.now(KST).date()-timedelta(days=200+i+(30 if supplied else 0))
   with seeded_db.begin() as c:iid,nid=insert_note(c,day)
   barrier=Barrier(2)
   def write(n):
    barrier.wait(timeout=15)
    try:
     result=notes.patch(user,nid,NotePatchIn(version=1 if supplied else None,content=content(f'[TEST] 화면 {n}')))
     return dict(status=200,value=result['note']['content']['items'][0]['value'],version=result['note']['version'])
    except ApiError as e:return dict(status=e.status,code=e.code)
   with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(write,(1,2)))
   with seeded_db.connect() as c:after=dict(c.execute(text('SELECT content,version FROM daily_notes WHERE id=:id'),dict(id=nid)).mappings().one())
   success=sum(r['status']==200 for r in results);conflicts=sum(r['status']==409 for r in results)
   assert (success,conflicts,after['version'])==((1,1,2) if supplied else (2,0,3))
   cases.append(dict(version_supplied=supplied,pair=i+1,results=results,stored=after,overwritten_accepted_updates=success-1))
 save('알림장-19',cases,{str(s):dict(pairs=20,success=sum(r['status']==200 for c in cases if c['version_supplied']==s for r in c['results']),conflicts=sum(r['status']==409 for c in cases if c['version_supplied']==s for r in c['results']),overwrites=sum(c['overwritten_accepted_updates'] for c in cases if c['version_supplied']==s)) for s in (True,False)})
