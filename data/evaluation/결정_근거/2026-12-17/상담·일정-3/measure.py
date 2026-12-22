import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID
from sqlalchemy import create_engine, text
from tools.eval_compare import env
env.configure()
from app.modules.consultations import preparation as prep
from app.modules.orchestration.interfaces import Scope

org,room,teacher,booking,prior=[UUID(int=i) for i in range(1,6)]
actor=SimpleNamespace(id=teacher,role='teacher',org_id=org,is_active=True)
rows=[]
engine=create_engine(env._url())
with engine.connect() as c, patch.object(prep.records.users,'get_user',return_value=actor), \
     patch.object(prep.records,'build_scope'), patch.object(prep.ports,'consult_history',return_value=[{'id':booking},{'id':prior}]):
    c.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    c.exec_driver_sql("CREATE TEMP TABLE children(org_id uuid,id uuid,display_name text)")
    c.exec_driver_sql("""CREATE TEMP TABLE daily_records(org_id uuid,classroom_id uuid,child_id uuid,
        note_date date,id int,body text,created_at int,deleted_at int)""")
    c.exec_driver_sql("""CREATE TEMP TABLE consultation_notes(org_id uuid,booking_id uuid,confirmed_by uuid,
        status text,confirmed_at int,content jsonb)""")
    for key,who,state in [(prior,teacher,'confirmed'),(prior,room,'confirmed'),(booking,teacher,'confirmed'),(prior,teacher,'draft')]:
        c.execute(text("""INSERT INTO consultation_notes VALUES(:org,:key,:who,:state,1,
           jsonb_build_object('summary',CAST(:label AS text)))"""),
           dict(org=org,key=key,who=who,state=state,label='식사' if (key,who,state)==(prior,teacher,'confirmed') else '제외'))
    for i in range(30):
        lag=(0,1,3,6,7,2)[i%6]
        day=date(2026,12,14)+timedelta(days=i//6)
        child=UUID(int=i+10)
        scope=Scope(org,room,teacher,day,teacher,child)
        target=f'채소를 {i+1}번 맛보았어요.'
        fixtures=[(child,lag,target,None),(child,0,'그림을 그렸어요.',None),
                  (child,0,'지운 기록',1),(room,0,'다른 아이 기록',None)]
        if i%6==5:
            fixtures.extend((child,lag,x,None) for x in ['책을 읽었어요.','블록을 쌓았어요.','공을 던졌어요.'])
        for j,(kid,age,body,deleted) in enumerate(fixtures):
            c.execute(text("""INSERT INTO daily_records VALUES(:o,:r,:k,:d,:j,:b,:j,:del)"""),
                      dict(o=org,r=room,k=kid,d=day-timedelta(days=age),j=i*10+j,b=body,**{'del':deleted}))
        with patch.object(prep,'_scope',return_value=scope):
            memo=prep.private_memo(c,org,actor,booking)
            try:
                prep.private_memo(c,org,SimpleNamespace(id=room),booking)
            except PermissionError:
                denied=True
            else:
                denied=False
        assert denied and memo['summaries']==['식사']
        week=[r['content'] for n in range(7) for r in prep.records.child_records(c,org,scope,day-timedelta(days=n))]
        today=memo['observations']
        assert not set(week+today).intersection({'지운 기록','다른 아이 기록'})
        rows.append(dict(case=i+1,day=str(day),age_days=lag,rank=4 if i%6==5 else 1+(lag==0),
                         today_n=len(today),week_n=len(week),today_miss=int(target not in today),
                         week_miss=int(target not in week),other_denied=denied))
    c.rollback()
engine.dispose()
totals={k:sum(r[k] for r in rows) for k in ('today_n','week_n','today_miss','week_miss','other_denied')}
out=dict(commit='ad2958df',totals=totals,cases=rows)
Path(__file__).with_name('results.json').write_text(json.dumps(out,indent=2)+'\n')
print('[TEST]',totals)
