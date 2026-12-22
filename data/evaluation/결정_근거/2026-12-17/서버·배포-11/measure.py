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

def test_broker(monkeypatch):
    from app.core import jobs
    from app import worker
    connection=Mock();connection.ensure_connection.side_effect=ConnectionError('[TEST]')
    ctx=Mock();ctx.__enter__=Mock(return_value=connection);ctx.__exit__=Mock(return_value=False)
    factory=Mock(return_value=ctx);monkeypatch.setattr(worker.celery_app,'connection_for_write',factory)
    jobs.check_broker();assert factory.call_args.kwargs==dict(connect_timeout=2)
    assert connection.ensure_connection.call_args.kwargs==dict(max_retries=0)
    cases=[]
    for policy in ('single','retry'):
     for outage in (0,1,3):
      for ambiguous in (False,True):
       clock=[0];accepted=[];calls=[]
       def send(*,args,retry):
        assert retry is False;calls.append(clock[0])
        if ambiguous:accepted.append(args[0]);raise ConnectionError('[TEST] lost ack')
        if clock[0]<outage:raise ConnectionError('[TEST] down')
        accepted.append(args[0])
       monkeypatch.setattr(worker.request_agent,'apply_async',send)
       for n in range(1 if policy=='single' else 3):
        jobs.publish('request','[TEST] sample');clock[0]+=1
        if accepted and not ambiguous:break
       cases.append(dict(policy=policy,outage=outage,ambiguous=ambiguous,calls=calls,
        accepted=len(accepted),duplicate=max(0,len(accepted)-1),last_call_second=calls[-1]))
    save('서버·배포-11',cases,{p:dict(scenarios=6,accepted=sum(c['accepted'] for c in cases if c['policy']==p),
      duplicates=sum(c['duplicate'] for c in cases if c['policy']==p)) for p in ('single','retry')},
      startup=dict(connect_timeout=2,max_retries=0,exception_escaped=False),
      limits='전달·응답 유실과 시계가 대역이에요. 실제 중개 서버 중단·자동 복구 시간·작업 실행 중복은 측정하지 않았어요.')
