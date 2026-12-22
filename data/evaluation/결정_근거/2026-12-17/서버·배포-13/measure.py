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

def test_foreign_keys(seeded_db):
    cases=[]
    with seeded_db.begin() as c:
      other=c.scalar(text("INSERT INTO organizations(name) VALUES ('[TEST] 비교 원') RETURNING id"))
    with seeded_db.connect() as conn:
      constraints=[dict(r) for r in conn.execute(text("""SELECT t.relname AS table_name,c.conname AS name,
       pg_get_constraintdef(c.oid) AS definition,c.conrelid,c.confrelid,c.conkey,c.confkey
       FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
       WHERE c.contype='f' AND n.nspname='public' ORDER BY t.relname,c.conname""")).mappings()]
      attrs={(r.relid,r.attnum):r.attname for r in conn.execute(text("SELECT attrelid AS relid,attnum,attname FROM pg_attribute WHERE attnum>0 AND NOT attisdropped"))}
      for c in constraints:
       c['columns']=[attrs[(c['conrelid'],n)] for n in c['conkey']]
       c['target_columns']=[attrs[(c['confrelid'],n)] for n in c['confkey']]
      tables=conn.scalars(text("""SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='org_id' ORDER BY table_name""")).all()
      for table in tables:
       token=conn.scalar(text("""SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name=:table AND column_name='id'"""),dict(table=table))
       if not token:continue
       row=conn.execute(text(f'SELECT id,org_id FROM "{table}" LIMIT 1')).first()
       if not row:continue
       sp=conn.begin_nested()
       try:
        conn.execute(text(f'UPDATE "{table}" SET org_id=:other WHERE id=:id'),dict(other=other,id=row.id))
        cases.append(dict(table=table,mutation='org_id',outcome='accepted',rows=1))
       except IntegrityError as e:cases.append(dict(table=table,mutation='org_id',outcome='rejected',sqlstate=e.orig.sqlstate,constraint=e.orig.diag.constraint_name))
       finally:sp.rollback()
      gaps=[dict(table=c['table_name'],name=c['name'],columns=c['columns'],target_columns=c['target_columns']) for c in constraints
       if 'org_id' not in c['columns'] 
       and conn.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=:oid AND attname='org_id' AND NOT attisdropped)"),dict(oid=c['confrelid']))]
    save('서버·배포-13',cases,dict(foreign_keys=len(constraints),composite_org=sum('org_id' in c['columns'] for c in constraints),
      tested_tables=len(cases),rejected=sum(c['outcome']=='rejected' for c in cases),accepted=sum(c['outcome']=='accepted' for c in cases)),
      constraints=constraints,org_target_without_composite=gaps,
      limits='시드가 있는 id·org_id 표에서 기관 번호 변경을 시험했어요. 모든 관계별 교차 연결과 API 권한 전체를 통과시킨 결과는 아니에요.')
