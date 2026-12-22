"""[TEST] 결정별 작은 표본. 외부 전송과 모델 호출은 없어요."""
import inspect
import json
import os
import textwrap
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta
from pathlib import Path
from threading import Barrier
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock,patch
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from tests.conftest import db_engine,seeded_db,alembic_config
from app.mock import seed
from app.core.schedule import KST

OUT=Path(os.environ.get('P1N3_OUT',Path(__file__).parent))

def save(rid,cases,summary,**extra):
    target=OUT if OUT.name==rid else OUT/rid; target.mkdir(parents=True,exist_ok=True)
    data=dict(commit='ad2958df',model_calls=0,cases=cases,summary=summary,**extra)
    (target/'results.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str)+'\n')
    print('[TEST]',rid,summary)

def variant(fn,old,new):
    src=textwrap.dedent(inspect.getsource(fn)); assert old in src
    ns=dict(fn.__globals__); exec(src.replace(old,new),ns); return ns[fn.__name__]

def request(conn,kind='consultation'):
    return conn.scalar(text("""INSERT INTO requests(org_id,classroom_id,child_id,requester_id,
      client_request_id,type,body,assignee_id) VALUES (:org,:room,:child,:parent,
      gen_random_uuid()::text,:kind,'[TEST] 가상 요청',:teacher) RETURNING id"""),
      dict(org=seed.ORG,room=seed.CLASS_STAR,child=seed.CHILD,parent=seed.PARENT,kind=kind,teacher=seed.TEACHER))

def test_event_history(seeded_db):
    from fastapi import BackgroundTasks
    from app.api.schemas.actions import DecisionIn
    from app.core import users
    from app.modules.cards import cards
    cases=[];teacher=users.get_user(seed.TEACHER)
    for i in range(20):
      with seeded_db.begin() as conn:
       rid=request(conn,'inquiry')
       conn.execute(text("UPDATE requests SET status='awaiting_review' WHERE id=:id"),dict(id=rid))
       cid=conn.scalar(text("""INSERT INTO cards(org_id,request_id,kind,status,assignee_id,draft)
        VALUES (:org,:rid,'reply_draft','pending',:t,'{"text":"[TEST] 확인한 답변"}') RETURNING id"""),
        dict(org=seed.ORG,rid=rid,t=seed.TEACHER))
      for version,decision in enumerate(('hold','resume','approve'),1):
       args=dict(version=version,decision=decision)
       if decision=='hold':args.update(reason_text='[TEST] 확인 대기',hold_until=date.today()+timedelta(days=5))
       cards.decide(teacher,cid,DecisionIn(**args),BackgroundTasks())
      with seeded_db.connect() as conn:
       history=[dict(r) for r in conn.execute(text('SELECT id,action,from_status,to_status FROM events WHERE card_id=:id ORDER BY id'),dict(id=cid)).mappings()]
       card=dict(conn.execute(text('SELECT status,version FROM cards WHERE id=:id'),dict(id=cid)).mappings().one())
       approvals=conn.scalar(text('SELECT count(*) FROM approvals WHERE card_id=:id'),dict(id=cid))
      state='pending'
      transition={'held':'on_hold','resumed':'pending','approved':'approved','sent':'done'}
      for event in history:state=transition[event['action']]
      assert state==card['status']=='done' and card['version']==4 and approvals==3
      cases.append(dict(card=str(cid),events=history,current=card,reconstructed=state,matches=True,approvals=approvals))
    with seeded_db.connect() as conn:
      status_type=conn.execute(text("SELECT data_type FROM information_schema.columns WHERE table_name='cards' AND column_name='status'")).scalar_one()
      sp=conn.begin_nested()
      try:conn.execute(text("UPDATE cards SET status='[TEST] invalid' WHERE id=:id"),dict(id=cid));raise AssertionError('invalid status accepted')
      except IntegrityError as e:invalid_code=e.orig.sqlstate
      finally:sp.rollback()
      sp=conn.begin_nested();changed=conn.execute(text("UPDATE events SET to_status='received' WHERE id=:id"),dict(id=history[0]['id'])).rowcount;sp.rollback()
    save('서버·배포-14',cases,dict(cards=20,events=sum(len(c['events']) for c in cases),mismatches=0,status_type=status_type,
      invalid_status_sqlstate=invalid_code,history_update_allowed=changed==1),
      limits='보류·재개·승인한 가상 카드 20장의 실제 저장 이력을 업무 동작으로 재구성했어요. DB 직접 수정은 허용됐으며 이력 불변 권한을 보장하지 않아요.')
