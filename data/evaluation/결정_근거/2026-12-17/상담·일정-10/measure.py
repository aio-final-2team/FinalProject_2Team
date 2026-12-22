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

def test_calendar(monkeypatch):
    from app.core import calendar
    cases=[]
    for period in (7,28):
      for shift in (0,1,8,15):
       for rep in range(5):
        start=date(2026,1,1)+timedelta(days=rep)
        dates=[start+timedelta(days=i*period) for i in range(6)]
        moved=dates[3]+timedelta(days=shift)
        other=dates[:3]+[moved]+dates[4:]
        byday={}
        for doc,days in [('a',dates),('b',other)]:
         for day in days:byday.setdefault(day,set()).add(doc)
        expected=set() if not shift else {tuple(sorted((dates[3],moved)))}
        for cap in (7,14,28):
         monkeypatch.setattr(calendar,'CLASH_DAYS',cap)
         found={tuple(sorted((day,d))) for day in byday for d in calendar.clashing(byday,day) if day!=d}
         cases.append(dict(period=period,shift=shift,repeat=rep+1,cap=cap,
             expected=[list(p) for p in sorted(expected)],found=[list(p) for p in sorted(found)],
             false_positive=len(found-expected),missed=len(expected-found)))
    summary={str(cap):dict(cases=len(g:=[c for c in cases if c['cap']==cap]),
      false_positive=sum(c['false_positive'] for c in g),missed=sum(c['missed'] for c in g)) for cap in (7,14,28)}
    assert all(c['false_positive']==0 for c in cases if c['shift']==0)
    save('상담·일정-10',cases,summary)
