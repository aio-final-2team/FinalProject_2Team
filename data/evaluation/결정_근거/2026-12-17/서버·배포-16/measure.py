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

def test_config(monkeypatch):
    from app.core import config
    cases=[]
    for backend,env in [('mock','development'),('db','development'),('mock','production'),('db','prod')]:
     for label,value in [('unset',None),('default',config._MOCK_JWT_SECRET),('example',config._EXAMPLE_JWT_SECRET),
       ('ascii31','x'*31),('ascii32','x'*32),('unicode30','가'*10),('unicode33','가'*11)]:
      with patch.dict(os.environ,{},clear=True):
       os.environ.update(DATA_BACKEND=backend,APP_ENV=env,ALLOW_MOCK_SMS='true')
       if value is not None:os.environ['JWT_SECRET']=value
       error=None
       try:config.load_settings();passed=True
       except ValueError as e:passed=False;error=str(e).split(':')[0]
       expected=(backend=='mock' and env=='development') or label in ('ascii32','unicode33')
       assert passed==expected
       cases.append(dict(backend=backend,environment=env,key_case=label,key_bytes=None if value is None else len(value.encode()),passed=passed,error=error))
    save('서버·배포-16',cases,dict(cases=len(cases),passed=sum(c['passed'] for c in cases),rejected=sum(not c['passed'] for c in cases)),
      limits='설정 로더를 격리 환경 변수로 실행했어요. 운영 서버 시작·포트·DB 연결은 시험하지 않았어요. 배포 mock 문자 허용은 다른 검사와의 분리를 위해 켰어요.')
