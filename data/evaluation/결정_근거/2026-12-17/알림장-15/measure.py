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


def test_late_preservation(seeded_db,monkeypatch):
 from app.core import config,users
 from app.api.schemas.actions import NoteDraftIn,NotePatchIn
 from app.modules.daily_notes import notes,runner,stub_writer
 user=users.get_user(seed.TEACHER);cases=[];original=runner._payload
 monkeypatch.setattr(notes,'dispatch',lambda *a:None)
 monkeypatch.setattr(runner,'settings',replace(runner.settings,daily_note_writer='stub'))
 def one_child(conn,entry):
  p=original(conn,entry);p['children']=[c for c in p['children'] if c['child_id']==str(seed.CHILD)];return p
 monkeypatch.setattr(runner,'_payload',one_child)
 seq=0
 for design in ('a','legacy'):
  monkeypatch.setattr(config,'settings',replace(config.settings,agent_design=design))
  for mode in ('edit_before','edit_during','confirm_during','superseded','control','sent'):
   for repeat in range(10):
    seq+=1;day=datetime.now(KST).date()-timedelta(days=seq)
    body=NoteDraftIn(classroom_id=seed.CLASS_STAR,note_date=day,activities='[TEST] 놀이',supplies='',child_memos=[{'child_id':seed.CHILD,'memo':'[TEST] 초기 놀이'}])
    iid=notes.draft(user,body,BackgroundTasks())[0]['input_id']
    monkeypatch.setattr(runner,'_write',lambda payload,*a,**kw:stub_writer.write(payload))
    runner.run_daily_note_drafts(iid)
    with seeded_db.connect() as c:
     note=dict(c.execute(text('SELECT * FROM daily_notes WHERE input_id=:id'),dict(id=iid)).mappings().one())
    # 부가 확인을 실제 저장 API로 해소한 뒤, 보호된 편집·확인을 별도로 배치해요.
    checks=[c['id'] for c in note['open_checks']]
    if checks:notes.patch(user,note['id'],NotePatchIn(resolved_checks=checks))
    expected=content('[TEST] 교사 수정')
    if mode=='sent':
     notes.patch(user,note['id'],NotePatchIn(content=expected,confirm=True))
     with seeded_db.begin() as c:c.execute(text("UPDATE daily_notes SET status='sent',sent_at=now() WHERE id=:id"),dict(id=note['id']))
     from app.core.errors import ApiError
     try:notes.regenerate(user,iid,BackgroundTasks());code='allowed'
     except ApiError as e:code=e.code
     assert code=='INVALID_TRANSITION';cases.append(dict(design=design,mode=mode,repeat=repeat+1,regenerate=code,overwrite=False));continue
    if mode=='edit_before':notes.patch(user,note['id'],NotePatchIn(content=expected))
    notes.regenerate(user,iid,BackgroundTasks())
    def delayed(payload,token,**kw):
     rows=stub_writer.write(payload)
     for row in rows:row['content']=content('[TEST] 늦은 생성')
     if mode in ('edit_during','superseded'):
      notes.patch(user,note['id'],NotePatchIn(content=expected))
     elif mode=='confirm_during':
      notes.patch(user,note['id'],NotePatchIn(content=expected,confirm=True))
     if mode=='superseded':
      with seeded_db.begin() as c:c.execute(text("UPDATE daily_note_inputs SET activities='[TEST] 새 입력' WHERE id=:id"),dict(id=iid))
     return rows
    monkeypatch.setattr(runner,'_write',delayed)
    runner.run_daily_note_drafts(iid)
    with seeded_db.connect() as c:
     after=dict(c.execute(text('SELECT content,status FROM daily_notes WHERE id=:id'),dict(id=note['id'])).mappings().one())
    target=content('[TEST] 늦은 생성') if mode=='control' else expected
    overwrite=after['content']!=target;assert not overwrite,(design,mode,after,target)
    if mode=='confirm_during':assert after['status']=='ready'
    cases.append(dict(design=design,mode=mode,repeat=repeat+1,stored=after,expected=target,overwrite=overwrite))
 save('알림장-15',cases,{m:dict(cases=len(g:=[c for c in cases if c['mode']==m]),overwrites=sum(c['overwrite'] for c in g)) for m in ('edit_before','edit_during','confirm_during','superseded','control','sent')},limits='한 아이로 payload 범위만 좁혔고 모델 반환은 고정 문장 대역이에요. 시간 지연 대신 저장 전후 순서를 직접 배치했어요.')

def test_token_guard(seeded_db,monkeypatch):
 from app.core import config,users
 from app.api.schemas.actions import NoteDraftIn
 from app.modules.daily_notes import notes,runner,stub_writer
 user=users.get_user(seed.TEACHER);cases=[];original=runner._payload
 monkeypatch.setattr(notes,'dispatch',lambda *a:None)
 def one_child(conn,entry):
  p=original(conn,entry);p['children']=[c for c in p['children'] if c['child_id']==str(seed.CHILD)];return p
 monkeypatch.setattr(runner,'_payload',one_child)
 for design in ('a','legacy'):
  monkeypatch.setattr(config,'settings',replace(config.settings,agent_design=design))
  for repeat in range(10):
   day=datetime.now(KST).date()-timedelta(days=500+repeat+(20 if design=='legacy' else 0))
   iid=notes.draft(user,NoteDraftIn(classroom_id=seed.CLASS_STAR,note_date=day,activities='[TEST] 옛 입력',supplies='',child_memos=[{'child_id':seed.CHILD,'memo':'[TEST] 놀이'}]),BackgroundTasks())[0]['input_id']
   tokens={}
   def delayed(payload,token,**kw):
    tokens['before']=token;rows=stub_writer.write(payload)
    with seeded_db.begin() as c:
     tokens['after']=c.scalar(text("UPDATE daily_note_inputs SET activities='[TEST] 새 입력' WHERE id=:id RETURNING xmin::text"),dict(id=iid))
    return rows
   monkeypatch.setattr(runner,'_write',delayed)
   runner.run_daily_note_drafts(iid)
   with seeded_db.connect() as c:stored=c.scalar(text('SELECT count(*) FROM daily_notes WHERE input_id=:id'),dict(id=iid))
   assert tokens['before']!=tokens['after'] and stored==0
   cases.append(dict(design=design,repeat=repeat+1,tokens=tokens,stored=stored))
 save('알림장-15-token',cases,dict(cases=20,stored=sum(c['stored'] for c in cases)))
