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

def test_booking(seeded_db):
    from app.modules.consultations import bookings
    from app.core.errors import ApiError
    cases=[]
    plain=variant(bookings.book_slot,'lock_resources(connection, [slot])','pass')
    for policy,fn in [('ordered',bookings.book_slot),('db_only',plain)]:
     for i in range(30):
      kind=('teacher','room','both')[i%3]
      with seeded_db.begin() as conn:
       room=conn.scalar(text('SELECT id FROM rooms WHERE org_id=:org ORDER BY id LIMIT 1'),dict(org=seed.ORG))
       room2=conn.scalar(text("INSERT INTO rooms(org_id,name) VALUES (:org,'[TEST] 방 ' || gen_random_uuid()::text) RETURNING id"),dict(org=seed.ORG))
       rids=[request(conn),request(conn)]
      start=datetime(2027,3,1,10,tzinfo=KST)+timedelta(days=i+(40 if policy=='db_only' else 0))
      from psycopg.types.range import Range
      rows=[dict(id=None,org_id=seed.ORG,teacher_id=seed.TEACHER,room_id=room,period=Range(start,start+timedelta(minutes=30),'[)')),
        dict(id=None,org_id=seed.ORG,teacher_id=seed.TEACHER_OTHER if kind=='room' else seed.TEACHER,
        room_id=room2 if kind=='teacher' else room,period=Range(start,start+timedelta(minutes=30),'[)'))]
      barrier=Barrier(2)
      def run(pair):
       idx,row=pair;barrier.wait(timeout=10);t=perf_counter()
       try:
        with seeded_db.begin() as c:
         c.execute(text("SET LOCAL lock_timeout='5s'"))
         fn(c,row,request_id=rids[idx],confirmed_by=seed.TEACHER)
        return dict(status=200,ms=(perf_counter()-t)*1000)
       except ApiError as e:return dict(status=e.status,code=e.code,ms=(perf_counter()-t)*1000)
      with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(run,enumerate(rows)))
      with seeded_db.connect() as conn:
       stored=conn.scalar(text('SELECT count(*) FROM consultation_bookings WHERE request_id=ANY(CAST(:ids AS uuid[]))'),dict(ids=rids))
      assert sorted(r['status'] for r in result)==[200,409] and stored==1
      cases.append(dict(policy=policy,pair=i+1,collision=kind,results=result,stored=stored))
    save('상담·일정-13',cases,{p:dict(pairs=30,duplicate=sum(c['stored']>1 for c in cases if c['policy']==p),
       conflicts=sum(r['status']==409 for c in cases if c['policy']==p for r in c['results']),
       total_ms=round(sum(r['ms'] for c in cases if c['policy']==p for r in c['results']),3)) for p in ('ordered','db_only')},
       limits='각 카드만 잠그는 대조 대신 자원 잠금을 생략한 DB 배제 제약 대조예요. 동시 예약은 실제 DB에서 실행했어요.')
