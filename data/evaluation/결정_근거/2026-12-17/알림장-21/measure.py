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


def test_photo_sources(seeded_db):
 from app.modules.daily_notes.note_toolbox import NoteToolbox
 from app.modules.orchestration.interfaces import Scope
 from agents.graphs.daily_note import code_checks,PROBLEM
 cases=[]
 for repeat in range(20):
  day=datetime.now(KST).date()-timedelta(days=300+repeat);pids=[uuid4() for _ in range(10)]
  with seeded_db.begin() as c:
   for i,pid in enumerate(pids):
    c.execute(text("""INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status,created_at)
    VALUES(:id,:org,:room,:actor,:day,:path,'image/jpeg',10,:sha,'ready',:at)"""),dict(id=pid,org=seed.ORG,room=seed.CLASS_STAR,actor=seed.TEACHER,day=day,path=f'[TEST]/{pid}.jpg',sha=pid.hex*2,at=datetime.combine(day,datetime.min.time(),KST)+timedelta(seconds=i)))
    c.execute(text("""INSERT INTO class_photo_faces(id,org_id,photo_id,box,det,decision,candidates,child_id,decided_by,decided_at)
    VALUES(gen_random_uuid(),:org,:pid,'[0,0,10,10]',0.99,'auto','[]',:child,:actor,:at)"""),dict(org=seed.ORG,pid=pid,child=seed.CHILD,actor=seed.TEACHER if i%2 else None,at=datetime.now(KST) if i%2 else None))
  activity=[dict(title=f'[TEST] 활동 {i}',text=f'[TEST] 놀이 {i}',photo_ids=[str(pid)]) for i,pid in enumerate(pids)]
  target=Scope(seed.ORG,seed.CLASS_STAR,seed.TEACHER,day,teacher_id=seed.TEACHER,child_id=seed.CHILD)
  tools=NoteToolbox(seed.ORG,seed.CLASS_STAR,seed.CHILD,day,activity_items=activity,target=target)
  for cap in (5,10):
   fn=tools.call if cap==10 else variant(NoteToolbox.call,'[:10]','[:5]').__get__(tools)
   found=fn('child_photos',{'date':str(day)});ids=[p['photo_id'] for p in found]
   assert ids==list(map(str,pids[:cap]))
   assert all(p['content']==activity[j]['text'] and p['title']==activity[j]['title'] for j,p in enumerate(found))
   lines=[dict(key='child',label='아이 메모',value=p['content'],source=p['source']) for p in found]
   missing=str(uuid4());lines.append(dict(key='child',label='아이 메모',value='[TEST] 확인 불가 사진',source={'type':'photo','photo_id':missing}))
   checks=code_checks(lines,{'display_name':'[TEST] 아이','memo':'','requests':[]},[],found)
   counts=Counter(next(k for k in ('photo_auto_tag','photo_unverified') if c['problem']==PROBLEM[k]) for c in checks)
   assert counts==dict(photo_auto_tag=(cap+1)//2,photo_unverified=1)
   wanted=str(pids[repeat%10]);cases.append(dict(repeat=repeat+1,cap=cap,wanted=wanted,wanted_included=wanted in ids,returned=found,checks=checks,source_mismatch=0))
 save('알림장-21',cases,{str(cap):dict(activities=20,returned=sum(len(c['returned']) for c in cases if c['cap']==cap),needed_included=sum(c['wanted_included'] for c in cases if c['cap']==cap),source_mismatch=sum(c['source_mismatch'] for c in cases if c['cap']==cap),photo_auto_tag=sum(sum(ch['problem']==PROBLEM['photo_auto_tag'] for ch in c['checks']) for c in cases if c['cap']==cap),photo_unverified=sum(sum(ch['problem']==PROBLEM['photo_unverified'] for ch in c['checks']) for c in cases if c['cap']==cap)) for cap in (5,10)},limits='사진 메타데이터와 확인 표시를 대조했어요. 필요한 사진 순위를 고르게 정한 가상 분포이며 실제 모델의 문장 정확도는 재지 않았어요.')
