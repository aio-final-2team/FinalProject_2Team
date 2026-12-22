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

def test_batches(seeded_db,monkeypatch):
    from app.modules.notifications import delivery
    from app.modules.consultations import notes
    cases=[];now=datetime(2026,12,17,10,tzinfo=KST)
    for cap in (50,100,200):
      with seeded_db.begin() as conn:
       conn.execute(text('DELETE FROM notifications'))
       ids=conn.scalars(text("""INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,deliver_after,next_attempt_at)
        SELECT :org,:user,'new_card','[TEST]',gen_random_uuid()::text,:now,:now FROM generate_series(1,240) RETURNING id"""),
        dict(org=seed.ORG,user=seed.PARENT,now=now)).all()
      fn=variant(delivery.deliver_pending,'LIMIT 100',f'LIMIT {cap}')
      lock=seeded_db.connect();lock.begin();lock.execute(text('SELECT id FROM notifications WHERE id=ANY(:ids) FOR UPDATE'),dict(ids=ids[:10]))
      try:
       while True:
        t=perf_counter();n=fn(now);elapsed=(perf_counter()-t)*1000
        if not n:break
        cases.append(dict(kind='notifications',cap=cap,processed=n,ms=elapsed))
       with seeded_db.connect() as conn:remaining=conn.scalar(text("SELECT count(*) FROM notifications WHERE status='pending'"))
       assert remaining==10
      finally:lock.rollback();lock.close()
      assert fn(now)==10
      cases.append(dict(kind='notifications',cap=cap,processed=10,after_unlock=True,remaining_while_locked=remaining))
    with seeded_db.begin() as conn:
      room=conn.scalar(text('SELECT id FROM rooms WHERE org_id=:org LIMIT 1'),dict(org=seed.ORG))
      rids=[request(conn) for _ in range(240)]
      bids=[]
      for rid in rids:
       bids.append(conn.scalar(text("""INSERT INTO consultation_bookings(org_id,request_id,teacher_id,room_id,period,confirmed_by,status)
        VALUES (:org,:rid,:t,:room,tstzrange(:a,:b,'[)'),:t,'cancelled') RETURNING id"""),
        dict(org=seed.ORG,rid=rid,t=seed.TEACHER,room=room,a=now,b=now+timedelta(minutes=30))))
    for cap in (50,100,200):
      with seeded_db.begin() as conn:
       ids=[]
       for bid in bids:
        ids.append(conn.scalar(text("""INSERT INTO consultation_notes(org_id,booking_id,created_by,audio_path,created_at)
         VALUES (:org,:bid,:t,:path,:time) RETURNING id"""),
         dict(org=seed.ORG,bid=bid,t=seed.TEACHER,path='[TEST] '+str(bid),time=now-timedelta(days=10))))
      fn=variant(notes.expire,'LIMIT 200',f'LIMIT {cap}')
      lock=seeded_db.connect();lock.begin();lock.execute(text('SELECT id FROM consultation_notes WHERE id=ANY(CAST(:ids AS uuid[])) FOR UPDATE'),dict(ids=ids[:10]))
      try:
       while True:
        t=perf_counter();got=fn(now);elapsed=(perf_counter()-t)*1000
        if not got:break
        cases.append(dict(kind='notes',cap=cap,processed=len(got),ms=elapsed))
       with seeded_db.connect() as conn:remaining=conn.scalar(text('SELECT count(*) FROM consultation_notes'))
       assert remaining==10
      finally:lock.rollback();lock.close()
      assert len(fn(now))==10
      cases.append(dict(kind='notes',cap=cap,processed=10,after_unlock=True,remaining_while_locked=remaining))
    save('서버·배포-12',cases,{f'{kind}:{cap}':dict(processed=sum(c['processed'] for c in cases if c['kind']==kind and c['cap']==cap),
      batches=sum(1 for c in cases if c['kind']==kind and c['cap']==cap and not c.get('after_unlock')),
      total_ms=round(sum(c.get('ms',0) for c in cases if c['kind']==kind and c['cap']==cap),3)) for kind in ('notifications','notes') for cap in (50,100,200)},
      limits='각 240행·잠금 10행인 가상 대기열이에요. ms는 공유 시험 서버에서 한 번 관찰한 값이며 최적 단위나 운영 처리량을 뜻하지 않아요.')
