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
    data=dict(commit=os.environ.get('P1N3_COMMIT', 'working-tree'),model_calls=0,cases=cases,summary=summary,**extra)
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

def test_preference(monkeypatch):
    from app.modules.consultations import slots
    now=datetime(2026,12,17,10,tzinfo=KST)
    examples=[('월요일 오후',dict(weekdays=[0],part_of_day='pm')),
      ('화요일 오전',dict(weekdays=[1],part_of_day='am')),
      ('다음 주 금요일 오후 4시 이후',dict(date_from='2026-12-21',date_to='2026-12-27',weekdays=[4],after='16:00')),
      ('2026-12-21 오후 2시부터 4시',dict(date_from='2026-12-21',date_to='2026-12-21',after='14:00',before='16:00')),
      ('모레 오전 10시',dict(date_from='2026-12-19',date_to='2026-12-19',after='10:00',before='10:30')),
      ('내일 오후 3시 이전',dict(date_from='2026-12-18',date_to='2026-12-18',before='15:00')),
      ('차주 월요일 16:00 이후',dict(date_from='2026-12-21',date_to='2026-12-27',weekdays=[0],after='16:00')),
      ('수욜 낮 두 시부터 세 시',dict(weekdays=[2],after='14:00',before='15:00')),
      ('금요일 오후 네 시 이후',dict(weekdays=[4],after='16:00')),
      ('이번 토요일 아침',dict(weekdays=[5],part_of_day='am')),
      ('2026-12-21부터 2026-12-23까지 오후',dict(date_from='2026-12-21',date_to='2026-12-23',part_of_day='pm')),
      ('아무 때나 괜찮아요',None)]
    cases=[]
    monkeypatch.delenv('LLM_MODEL_SUPERVISOR',raising=False)
    for body,expected in examples:
      for mode in ('rules','oracle','error','invalid'):
       model=None if mode=='rules' else Mock()
       if mode=='oracle':model.json.return_value=expected or {}
       if mode=='error':model.json.side_effect=TimeoutError('[TEST] timeout')
       if mode=='invalid':model.json.return_value={'weekdays':[9]}
       got=slots.read_preference(body,now,model=model)
       if mode in ('error','invalid'):assert got==slots.fallback_preference(body,now)
       cases.append(dict(text=body,mode=mode,expected=expected,actual=got,exact=got==expected,
                         raw_answer=expected or {} if mode=='oracle' else {'weekdays':[9]} if mode=='invalid' else None,
                         inputs=[] if model is None else [json.loads(c.args[1]) for c in model.json.call_args_list],
                         calls=0 if model is None else model.json.call_count))
    ctor=Mock(return_value=Mock(json=Mock(side_effect=TimeoutError('[TEST]'))))
    monkeypatch.setattr('agents.ask.OpenAIModel',ctor);monkeypatch.setenv('LLM_MODEL_SUPERVISOR','[TEST]')
    slots.read_preference('월요일',now)
    assert ctor.call_args.kwargs==dict(timeout=8.0,retry_delays=())
    save('상담·일정-11',cases,{m:dict(examples=12,exact=sum(c['exact'] for c in cases if c['mode']==m))
        for m in ('rules','oracle','error','invalid')},constructor=dict(timeout=8,retry_delays=[]),
        limits='정답 구조값 대역이며 실제 모델의 해석 정확도·8초 경과는 재지 않았어요.')
