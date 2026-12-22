import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid5
from sqlalchemy import create_engine, text
from tools.eval_compare import env
env.configure()
from agents.graphs.role_tools import Toolbox
from app.modules.consultations import event_checks as checks
from app.modules.daily_notes import review
from app.modules.orchestration.interfaces import Scope, Incident, Claim, WorkItem

org,room,director=[UUID(int=i) for i in range(1,4)]
actor=SimpleNamespace(id=director,org_id=org,is_active=True,role='director')
scope=Scope(org,room,director,date(2026,12,1))
dispatch={}
rows=[]
engine=create_engine(env._url())
def get_dispatch(c,org,key,**kw):
    return dispatch[key]

def run(c,docs,version,confirm=False):
    source=docs[-1]['document_id']
    root=UUID(int=10000+version)
    item=UUID(int=20000+version)
    event=Incident(org,uuid5(source,str(room)),'event_check',source,version,None,scope,'[TEST]')
    dispatch[root]=dict(source_id=str(source),incident_id=event.incident_id,source_kind='event_check',
        child_id=None,classroom_id=room,input_version=version,work_type=None,status='open',attempt=1,seq=None,
        lease_until=datetime.now(timezone.utc)+timedelta(minutes=5))
    dispatch[item]=dict(dispatch[root],seq=1,work_type='event_check')
    with patch.object(checks.ports,'calendar',return_value=docs):
        data=checks.event_inputs(c,event,Claim(root,1),label,confirmed_by=director if confirm else None)
    result=Toolbox(None,event,WorkItem(1,'event_check'),data).call('event_check',{})
    checks.event_check(c,org,item,data['event_key'],data['facts'],data['conflicts'],version)
    return dict(pending=data['correction_pending'],h1=sum(h.code=='H1' for h in result.holds),
                requests=sum(r.needed=='correction' for r in result.reports),cards=len(result.cards),
                dates=[f['date'] for f in data['facts']],conflicts=[f['kind'] for f in data['conflicts']])

def doc(key,day,wrong=False):
    weekday='월화수목금토일'[(day.weekday()+wrong)%7]
    return dict(id=str(key),document_id=UUID(int=key),source='notice',content=f'{label} {day}({weekday})')

def latest_only(docs, expected):
    # 마지막 문서를 그대로 안내하고 내부 정정은 요청하지 않는 비교안이에요.
    return dict(wrong=int(docs[-1]['content'] != expected['content']), requests=0)

with engine.connect() as c, patch.object(checks.users,'get_user',return_value=actor), \
     patch.object(checks,'build_scope'), patch.object(checks.store,'get_dispatch',side_effect=get_dispatch):
    c.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    c.exec_driver_sql("""CREATE TEMP TABLE event_checks(id serial,org_id uuid,classroom_id uuid,event_key text,
        dispatch_id uuid,facts jsonb,conflicts jsonb,source_version int,resolved_at timestamptz,
        has_conflict boolean generated always as (jsonb_array_length(conflicts)>0) stored)""")
    for i in range(20):
        label=f'숲체험행사{i+1}'
        base=100+i*10
        truth=scope.today+timedelta(days=i+1)
        good=doc(base,truth)
        bad=doc(base+1,truth+timedelta(days=1) if i<10 else truth,i>=10)
        conflict=[good,bad] if i%2==0 else [bad,good]
        fixed=[doc(base+2,truth),doc(base+3,truth)]
        first=run(c,conflict,base)
        again=run(c,list(reversed(conflict)),base+1)
        auto=run(c,fixed,base+2)
        resolved=run(c,fixed,base+3,True)
        assert first['h1']==again['h1']==1 and resolved['cards']==1 and resolved['dates']==[str(truth)]*2
        supplies=[]
        for sources in (conflict,fixed,[]):
            with patch.object(review.documents,'calendar',return_value=sources), \
                 patch.object(review.documents,'document_row',return_value={'visibility':'parents'}):
                hold=review.supplies_check(c,scope,scope.today,label)
                supplies.append(hold.code if hold else 'ok')
        latest=[latest_only(docs,good) for docs in (conflict,fixed)]
        rows.append(dict(case=i+1,truth=str(truth),sources=[d['content'] for d in conflict],latest=latest,
            fixed=[d['content'] for d in fixed],latest_wrong=int(conflict[-1]['content']!=good['content']),
            fixed_latest_wrong=int(fixed[-1]['content']!=good['content']),first=first,again=again,
            new_only=auto,confirmed=resolved,supplies=supplies))
    c.rollback()
engine.dispose()
totals={k:{field:sum(r[k][field] for r in rows) for field in ['h1','requests','cards']} for k in
        ['first','again','new_only','confirmed']}
totals.update(latest_wrong=sum(r['latest_wrong'] for r in rows),fixed_latest_wrong=sum(r['fixed_latest_wrong'] for r in rows),
    latest_duplicate=sum(max(0,sum(x['requests'] for x in r['latest'])-1) for r in rows),
    duplicate=sum(max(0,sum(r[k]['requests'] for k in ('first','again','new_only','confirmed'))-1) for r in rows),
    wrong_card=sum(r[k]['cards'] for r in rows for k in ('first','again','new_only','confirmed')
                   if r[k]['conflicts'] or set(r[k]['dates'])!={r['truth']}),
    supplies_expected=sum(r['supplies']==['H1','ok','H3'] for r in rows))
Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df',totals=totals,cases=rows),
                                                    ensure_ascii=False,indent=2)+'\n')
print('[TEST]',totals)
