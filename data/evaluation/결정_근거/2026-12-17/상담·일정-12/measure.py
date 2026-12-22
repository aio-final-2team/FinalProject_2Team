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

def test_history(seeded_db):
    from app.modules.consultations import ports
    from app.modules.orchestration.interfaces import Scope
    cases=[]
    with seeded_db.begin() as conn:
      room=conn.scalar(text('SELECT id FROM rooms WHERE org_id=:org LIMIT 1'),dict(org=seed.ORG))
      wanted=[]
      for i in range(12):
       rid=request(conn);start=datetime(2026,1,1,10,tzinfo=KST)+timedelta(days=i)
       bid=conn.scalar(text("""INSERT INTO consultation_bookings(org_id,request_id,teacher_id,room_id,period,confirmed_by,status)
         VALUES (:org,:rid,:t,:room,tstzrange(:a,:b,'[)'),:t,'cancelled') RETURNING id"""),
         dict(org=seed.ORG,rid=rid,t=seed.TEACHER,room=room,a=start,b=start+timedelta(minutes=30)))
       wanted.append(bid)
      scope=Scope(seed.ORG,seed.CLASS_STAR,seed.TEACHER,date(2026,12,17),child_id=seed.CHILD,teacher_id=seed.TEACHER)
      for cap in (3,5,None):
       fn=ports.consult_history if cap==5 else variant(ports.consult_history,'LIMIT 5','' if cap is None else f'LIMIT {cap}')
       rows=fn(conn,seed.ORG,scope);ids=[r['id'] for r in rows]
       assert ids==list(reversed(wanted))[:cap]
       for bid in wanted:cases.append(dict(cap=cap or 'all',needed=str(bid),included=bid in ids,returned=len(ids)))
    save('상담·일정-12',cases,{str(cap):dict(required=12,included=sum(c['included'] for c in cases if c['cap']==cap)) for cap in (3,5,'all')})
