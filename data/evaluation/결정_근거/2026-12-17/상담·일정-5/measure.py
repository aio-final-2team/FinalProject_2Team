import inspect, json, os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID
from sqlalchemy import create_engine, text
from tools.eval_compare import env
env.configure()
os.environ.update(VIDEO_PROVIDER='mock',WORK_HOURS='09:00-18:00',HOLIDAYS='')
from app.core import consultation_video as video
from app.core.errors import ApiError
from app.core.schedule import KST, working_day
from app.modules.consultations import slots
from app.core import consultation_alerts as alerts

def variant(fn, substitutions):
    source=inspect.getsource(fn)
    ns=vars(inspect.getmodule(fn)).copy()
    for before,after in substitutions.items():
        assert before in source
        source=source.replace(before,after)
    exec(source,ns)
    return ns[fn.__name__]

search={30:slots.find_consult_slots,20:variant(slots.find_consult_slots,
    {'minutes=30':'minutes=20','30 minutes':'20 minutes'})}
checks={'10/30':video.check}
for n in [0,10,30]:
    checks[f'{n}/{n}']=variant(video.check,{'start - timedelta(minutes=10), end + timedelta(minutes=30)':
        f'start - timedelta(minutes={n}), end + timedelta(minutes={n})'})
now=datetime(2026,12,7,8,tzinfo=KST)
org,teacher,room=[UUID(int=i) for i in range(1,4)]
days=[now.date()+timedelta(days=n) for n in range(15)]
available=[n for n,day in enumerate(days) if working_day(day)]
assert len(available)==11 and video.settings.video_provider=='mock'
engine=create_engine(env._url(),connect_args={'options':'-c timezone=Asia/Seoul'})
cases=[]
with engine.connect() as c:
    c.exec_driver_sql('SET LOCAL search_path TO pg_temp')
    for table,cols in {
        'users':'id uuid,org_id uuid,role text,is_active boolean',
        'rooms':'id uuid,org_id uuid,name text,is_active boolean',
        'staff_busy_blocks':'org_id uuid,user_id uuid,period tstzrange',
        'consultation_bookings':'org_id uuid,status text,teacher_id uuid,room_id uuid,period tstzrange,expected_end_at timestamptz',
        'consultation_slots':'org_id uuid,status text,teacher_id uuid,room_id uuid,period tstzrange,card_id uuid,chosen_at timestamptz'
    }.items():
        c.exec_driver_sql(f'CREATE TEMP TABLE {table}({cols})')
    c.execute(text("INSERT INTO rooms VALUES(:r,:o,'[TEST]',true)"),dict(r=room,o=org))
    c.execute(text("INSERT INTO users VALUES(:t,:o,'teacher',true)"),dict(t=teacher,o=org))
    for i in range(50):
        offset=available[1+i//5]
        gap=(15,20,30,45,90)[i%5]
        begin=now+timedelta(days=offset,hours=1+i%8)
        end=begin+timedelta(minutes=gap)
        c.exec_driver_sql('TRUNCATE pg_temp.staff_busy_blocks')
        c.execute(text("""INSERT INTO staff_busy_blocks VALUES
             (:o,:t,tstzrange(:lo,:a,'[)')),(:o,:t,tstzrange(:b,:hi,'[)'))"""),
             dict(o=org,t=teacher,lo=now,a=begin,b=end,hi=now+timedelta(days=16)))
        found={}
        for horizon in [7,14]:
            for size,fn in search.items():
                runs=[]
                for _ in range(2):
                    candidates=[]
                    for day in days[:horizon+1]:
                        candidates.extend(fn(c,teacher,day,org_id=org,now=now))
                    assert all(begin<=r['start']<r['end']<=end and r['end']-r['start']==timedelta(minutes=size)
                               for r in candidates)
                    runs.append([r['start'].isoformat() for r in candidates[:3]])
                assert runs[0]==runs[1]
                found[f'{horizon}/{size}']=runs
        # 입장 시각은 후보 유무와 분리해 이미 확정된 30분 예약을 사용해요.
        finish=begin+timedelta(minutes=30)
        booking=dict(period=dict(start=begin,end=finish),mode='video',status='confirmed',video_room='test')
        delta=(-31,-30,-11,-10,0,30,40,41,60,61)[(i//5+i%5)%10]
        accepted={}
        for key,fn in checks.items():
            try:
                fn(booking,begin+timedelta(minutes=delta),joining=True)
                accepted[key]=True
            except ApiError:
                accepted[key]=False
            left,right=map(int,key.split('/'))
            assert accepted[key]==(-left<=delta<=30+right)
        cases.append(dict(case=i+1,offset=offset,gap_minutes=gap,begin=begin.isoformat(),
                          starts=found,minutes_from_start=delta,accepted=accepted))
    c.rollback()
engine.dispose()
totals={}
for key in found:
    counts=[len(r['starts'][key][0]) for r in cases]
    totals[key]=dict(no_slots=counts.count(0),slots=sum(counts),three=counts.count(3))
failures={k:sum(not r['accepted'][k] for r in cases) for k in checks}
result=dict(commit='ad2958df',now=now.isoformat(),totals_per_run=totals,failures=failures,cases=cases)
result['failure_pct']={k:100*v/len(cases) for k,v in failures.items()}
start=now+timedelta(hours=1)
end=start+timedelta(minutes=30)
confirmed=dict(status='confirmed',start=start,end=end,id=1,org_id=org)
result['ending_by_minutes_left']={str(n):any(kind==alerts.ENDING for _,kind,_ in
    alerts.alerts([confirmed],end-timedelta(minutes=n))) for n in (11,10,1,0)}
result['valid_extra_minutes']={str(n):alerts.valid_delay(start,end,end+timedelta(minutes=n),start)
                               for n in (0,1,180,181)}
late=start.replace(hour=23)
result['valid_next_day']=alerts.valid_delay(late,late+timedelta(minutes=30),late+timedelta(hours=1),late)
assert list(result['ending_by_minutes_left'].values())==[False,True,True,False]
assert list(result['valid_extra_minutes'].values())==[False,True,True,False] and not result['valid_next_day']
Path(__file__).with_name('results.json').write_text(json.dumps(result,indent=2)+'\n')
print('[TEST]',totals,failures)
