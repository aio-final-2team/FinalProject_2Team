"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from datetime import date, datetime, timedelta
from uuid import uuid4
from sqlalchemy import text
from app.mock import seed
from app.core.schedule import KST
from app.modules.daily_notes import ports
from app.modules.requests import ports as rp
from app.modules.orchestration.interfaces import Scope

def test_measure(seeded_db, monkeypatch):
    today=date(2026,12,17)
    scope=Scope(seed.ORG,seed.CLASS_STAR,seed.PARENT,today,guardian_id=seed.PARENT,child_id=seed.CHILD)
    args=dict(org=seed.ORG,room=seed.CLASS_STAR,child=seed.CHILD,teacher=seed.TEACHER,parent=seed.PARENT)
    with seeded_db.begin() as c:
        c.execute(text('DELETE FROM daily_records WHERE child_id=:child'),args)
        for lag in range(31):
            day=today-timedelta(days=lag)
            for i in range(6):
                c.execute(text("INSERT INTO daily_records(org_id,classroom_id,child_id,note_date,body,author_id,created_at) VALUES (:org,:room,:child,:day,:body,:teacher,:created)"),dict(args,day=day,body=f'[TEST] 관찰 {lag}-{i}',created=datetime.combine(day,datetime.min.time(),KST)+timedelta(seconds=i)))
            for i in range(7):
                c.execute(text("INSERT INTO requests(org_id,classroom_id,child_id,requester_id,client_request_id,type,body,created_at) VALUES (:org,:room,:child,:parent,:key,'pickup',:body,:created)"),dict(args,key=str(uuid4()),body=f'[TEST] 귀가 {lag}-{i}',created=datetime.combine(day,datetime.min.time(),KST)+timedelta(seconds=i)))
    rows=[]
    for window in (7,14,30):
        with monkeypatch.context() as m:
            m.setattr(ports,'DAYS_BEFORE',window);m.setattr(rp,'DAYS_BEFORE',window)
            days=[]
            with seeded_db.connect() as c:
                for lag in range(31):
                    day=today-timedelta(days=lag)
                    try:
                        obs=ports.child_records(c,seed.ORG,scope,day); care=rp.care(c,seed.ORG,scope,day)
                        days.append(dict(lag=lag,records=len(obs),care=len(care)))
                    except PermissionError:
                        days.append(dict(lag=lag,records=0,care=0,rejected=True))
            rows.append(dict(window=window,allowed_days=sum(not r.get('rejected') for r in days),records=sum(r['records'] for r in days),care=sum(r['care'] for r in days),days=days))
    assert [r['records'] for r in rows]==[24,45,93]
    assert [r['care'] for r in rows]==[40,75,155]
    save(dict(strength='측정(가상 분포)',input=dict(days=31,records_per_day=6,care_per_day=7),cases=rows))
