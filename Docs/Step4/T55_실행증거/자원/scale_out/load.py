"""[TEST] 앞단(Caddy)을 거쳐 부하를 주고 서버 1대·2대를 비교한다. 결과는 out/<이름>.json
 grow.py <이름> --users 40 --seconds 60 --think 0 --asks 0 --photos 0
화면: users명이 think초 간격으로 주요 화면을 연다(think=0이면 답을 받자마자 다음 화면).
문의: 보호자들이 동시에 asks건. DB의 접수→초안 확인(events.checked)까지. 사진: photos장, 접수→정리 끝."""
import argparse,json,os,random,re,subprocess,sys,time,multiprocessing as mp,threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
import requests
H=Path(__file__).resolve().parent; KST=timezone(timedelta(hours=9)); ORG="3d7b6a61-1c33-51d5-ad84-346f185d981d"
BASE=os.environ["FRONT_URL"]+"/api/v1/"  # 앞단 주소
SSH=["ssh","-F",os.environ["SSH_CONFIG"]]  # 접속 이름: s1 기본 서버, s2 추가 서버
def ssh(host,cmd,**k): return subprocess.run([*SSH,host,cmd],capture_output=True,text=True,timeout=120,**k).stdout
def sql(q): return ssh("s1","docker exec -i yuchion-server-db-1 psql -XqAt -U yuchion -d yuchion",input=q).strip()
def call(c,m,p,t=None,**k):
    return c.request(m,BASE+p,headers={"X-Request-ID":"[TEST] "+str(uuid4())}|({"Authorization":"Bearer "+t} if t else {}),timeout=60,**k)
def login(names,pw):
    def one(n):
        r=call(requests,"POST","auth/login",json=dict(login_id=n,password=pw)); r.raise_for_status(); return r.json()
    with ThreadPoolExecutor(4) as p: return list(p.map(one,names))
def screens(u):
    role=u["user"]["role"]; day=datetime.now(KST).date(); cal=f"calendar?from={day.replace(day=1)}&to={day+timedelta(days=9)}"
    if role=="parent":
        kid=u["children"][0]; return [f"classrooms/{kid['classroom_id']}/posts?page=1&size=20",f"daily-notes?date={day}&child_id={kid['id']}","requests?page=1&size=20","notifications?page=1&size=20",cal]
    if role=="teacher": return ["cards?page=1&size=20","notifications?page=1&size=20","classrooms/%s/children"%u["user"]["classroom_ids"][0],"requests?page=1&size=20",cal]
    return ["overview","staff/reviews?page=1&size=20","cards?page=1&size=20","notifications?page=1&size=20",cal]
def crowd(users,first,think,until,q):
    def one(n,u):
        rng,paths,rows=random.Random(first+n),screens(u),[]
        with requests.Session() as c:
            time.sleep(rng.random()*max(think,.5))
            while (s:=time.time())<until.value:
                try: r=call(c,"GET",rng.choice(paths),u["access_token"]); code=r.status_code
                except requests.RequestException as e: code=type(e).__name__
                e=time.time(); rows.append((round(s,3),round((e-s)*1000,1),code)); time.sleep(max(0,think-(e-s)))
        return rows
    with ThreadPoolExecutor(len(users)) as p: q.put([r for rows in p.map(one,range(len(users)),users) for r in rows])
PROBE=r'''
import subprocess,time,select,sys,json
q="""SELECT (SELECT count(*) FROM pg_stat_activity WHERE datname='yuchion'),(SELECT count(*) FROM pg_stat_activity WHERE datname='yuchion' AND state='active')"""
p=subprocess.Popen("docker exec -i yuchion-server-db-1 psql -XqAt -U yuchion -d yuchion",shell=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) if sys.argv[1]=="db" else None
def cg():
    o={}
    for l in subprocess.run("docker ps --format '{{.Names}} {{.ID}}' --no-trunc",shell=True,capture_output=True,text=True).stdout.splitlines():
        n,i=l.split()
        try: o[n.replace("yuchion-server-","").rsplit("-",1)[0]]=int(open(f"/sys/fs/cgroup/system.slice/docker-{i}.scope/cpu.stat").read().split()[1])
        except OSError: pass
    return o
while True:
    v=list(map(int,open("/proc/stat").readline().split()[1:9])); m={l.split(":")[0]:int(l.split()[1])//1024 for l in open("/proc/meminfo")}
    r=dict(t=time.time(),cpu=[sum(v),v[3]+v[4]],avail=m["MemAvailable"],box=cg())
    if p: p.stdin.write(q+";\n"); p.stdin.flush(); r["db"]=p.stdout.readline().strip().split("|")
    print(json.dumps(r),flush=True)
    if select.select([sys.stdin],[],[],2)[0]: break
'''
class Probe:
    def __init__(s,host,db): 
        s.rows=[]; import shlex
        s.p=subprocess.Popen([*SSH,"-T",host,"python3 -c "+shlex.quote(PROBE)+" "+("db" if db else "no")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        threading.Thread(target=lambda:s.rows.extend(json.loads(l) for l in s.p.stdout),daemon=True).start()
    def end(s):
        try: s.p.stdin.close(); s.p.wait(20)
        except Exception: s.p.kill()
        return s.rows
def pct(a,b):
    d=b["cpu"][0]-a["cpu"][0]; return round(100*(1-(b["cpu"][1]-a["cpu"][1])/d),1) if d else 0
def digest(rows,a,b):
    r=[x for x in rows if a<=x["t"]<=b]
    if len(r)<2: return None
    s=r[-1]["t"]-r[0]["t"]; box={n:round((r[-1]["box"].get(n,0)-v)/s/1e4) for n,v in r[0]["box"].items() if n in r[-1]["box"]}
    o=dict(cpu=pct(r[0],r[-1]),cpu_max=max(pct(x,y) for x,y in zip(r,r[1:])),avail_min=min(x["avail"] for x in r),box=box)
    if "db" in r[0]: o.update(conn_max=max(int(x["db"][0]) for x in r),active_max=max(int(x["db"][1]) for x in r))
    return o
def quant(v):
    v=sorted(v); return dict(n=len(v),p50=v[len(v)//2],p95=v[int(len(v)*.95)],max=v[-1]) if v else {}
def main():
    P=argparse.ArgumentParser(); P.add_argument("label"); P.add_argument("--users",type=int,default=0); P.add_argument("--seconds",type=int,default=60); P.add_argument("--think",type=float,default=0)
    P.add_argument("--asks",type=int,default=0); P.add_argument("--photos",type=int,default=0); P.add_argument("--procs",type=int,default=4); P.add_argument("--warm",type=float,default=5); P.add_argument("--no-reset",action="store_true"); P.add_argument("--s2",default="s2"); P.add_argument("--notes",action="store_true"); P.add_argument("--cut-after",type=float,default=0)
    o=P.parse_args(); path=H/"runs"/f"{o.label}.json"
    if path.exists(): sys.exit("이미 있음")
    os.nice(-10); pw=ssh("s1","docker exec yuchion-server-api-1 printenv QA_PASSWORD").strip()
    if not o.no_reset: t=login(["tw.teacher01"],pw)[0]["access_token"]; r=call(requests,"POST","qa/sandbox/reset",t,json={}); assert r.ok,r.text[:200]
    names=sql(f"SELECT login_id FROM users WHERE org_id='{ORG}' AND login_id LIKE 'tw.%' AND role IN ('parent','teacher','director') ORDER BY role='parent', login_id").splitlines()
    staff=[n for n in names if "parent" not in n][:4]; parents=[n for n in names if "parent" in n]
    us=[u for u in login(staff+parents[:36],pw) if u["user"]["role"]=="director" or u["user"].get("classroom_ids") or u.get("children")]; staff_u,parent_u=[u for u in us if u["user"]["role"]!="parent"],[u for u in us if u.get("children")]
    probes=[Probe("s1",True),Probe(o.s2,False)]; until=mp.Value("d",time.time()+o.seconds+o.warm); q=mp.Queue(); ps=[]
    if o.users:
        crew=[us[i%len(us)] for i in range(o.users)]
        for k in range(o.procs): ps.append(mp.Process(target=crowd,args=(crew[k::o.procs],1000*k,o.think,until,q))); ps[-1].start()
    time.sleep(o.warm); out=dict(tag="[TEST]",args=vars(o),started=datetime.now(KST).isoformat()); a=time.time(); since=datetime.fromtimestamp(a-1,timezone.utc).isoformat(); pre="grow"+uuid4().hex; bad=[]
    def ask(i):
        u=parent_u[i%len(parent_u)]; r=call(requests,"POST","requests",u["access_token"],json=dict(type="inquiry",child_id=u["children"][0]["id"],body="[TEST] 별빛반 12월 18일 재롱잔치 준비물로 어떤 양말을 챙기면 되나요?",client_request_id=f"{pre}-{i}"))
        if r.status_code!=202: bad.append((r.status_code,r.text[:200]))
    def upload(n):
        fs=sorted((H.parents[4]/"data/fixtures/virtual_photos/scenes").glob("*.jpg")); fs=[fs[(n*20+j)%len(fs)] for j in range(min(20,o.photos-n*20))]
        day=(datetime.now(KST).date()-timedelta(days=2)); t=next(u for u in staff_u if u["user"]["role"]=="teacher"); r=call(requests,"POST",f"classrooms/{t['user']['classroom_ids'][0]}/class-photos?taken_on={day}",t["access_token"],files=[("files",(f.name,f.read_bytes(),"image/jpeg")) for f in fs])
        if not r.ok: bad.append((r.status_code,r.text[:200]))
    if o.cut_after:  # 문의를 보내고 몇 초 뒤 추가 서버의 전원을 끊는다(정리할 틈 없음)
        def cut(): out["cut_s"]=round(time.time()-a,1); ssh(o.s2,'sudo sh -c "echo o > /proc/sysrq-trigger"')
        threading.Timer(o.cut_after,cut).start()
    def draft():
        t=next(u for u in staff_u if u["user"]["role"]=="teacher"); k=t["access_token"]; room=t["user"]["classroom_ids"][0]; kids=call(requests,"GET",f"classrooms/{room}/children",k).json()["items"]
        r=call(requests,"POST","daily-notes/drafts",k,json=dict(classroom_id=room,note_date=datetime.now(KST).date().isoformat(),activities="[TEST] 블록 놀이와 바깥 놀이",supplies="[TEST] 물통",child_memos=[dict(child_id=c["id"],memo="[TEST] 친구와 블록을 쌓았어요") for c in kids]))
        if not r.ok: bad.append((r.status_code,r.text[:200]))
        out["notes"]=dict(children=len(kids))
    if o.notes: draft()
    with ThreadPoolExecutor(32) as p: list(p.map(ask,range(o.asks))); list(p.map(upload,range((o.photos+19)//20)))
    ends={}
    while o.asks or o.photos or o.notes:
        left=sql(f"SELECT (SELECT count(*) FROM requests r WHERE client_request_id LIKE '{pre}-%' AND NOT EXISTS(SELECT FROM events e WHERE e.request_id=r.id AND e.action='checked')),(SELECT count(*) FROM class_photos WHERE created_at>='{since}' AND org_id='{ORG}' AND status='processing'),(SELECT count(*) FROM daily_note_inputs WHERE org_id='{ORG}' AND created_at>='{since}' AND draft_status IN('queued','running'))").split("|")
        for k,v in zip(("asks","photos","notes"),left):
            if v=="0": ends.setdefault(k,round(time.time()-a,1))
        if left==["0","0","0"] or time.time()-a>1200: break
        time.sleep(2)
    if o.asks or o.photos: until.value=time.time()
    rows=[r for _ in ps for r in q.get()]; [p.join() for p in ps]; b=time.time()
    b=min(b,until.value) if o.users else b
    if o.asks:
        v=[float(x) for x in sql(f"SELECT round(extract(epoch FROM min(e.created_at)-r.created_at),2) FROM requests r JOIN events e ON e.request_id=r.id AND e.action='checked' WHERE client_request_id LIKE '{pre}-%' GROUP BY r.id,r.created_at").splitlines()]
        st=sql(f"SELECT status,count(*) FROM requests WHERE client_request_id LIKE '{pre}-%' GROUP BY 1"); out["asks"]=quant(v)|dict(mean=round(sum(v)/max(len(v),1),2),status=st.replace("\n"," "),failed=o.asks-len(v))
    out["done_s"]=ends
    if o.asks or o.photos or o.notes: out["twice"]=dict(zip(("cards","faces","notes"),sql(f"SELECT (SELECT count(*) FROM (SELECT request_id,kind FROM cards c JOIN requests r ON r.id=c.request_id WHERE client_request_id LIKE '{pre}-%' GROUP BY 1,2 HAVING count(*)>1) x),(SELECT count(*) FROM (SELECT photo_id,box::text FROM class_photo_faces f JOIN class_photos p ON p.id=f.photo_id WHERE p.org_id='{ORG}' AND p.created_at>='{since}' GROUP BY 1,2 HAVING count(*)>1) x),(SELECT count(*) FROM (SELECT input_id,child_id FROM daily_notes WHERE org_id='{ORG}' AND created_at>='{since}' GROUP BY 1,2 HAVING count(*)>1) x)").split("|")))
    if o.notes: out["notes"]["saved"]=int(sql(f"SELECT count(*) FROM daily_notes WHERE org_id='{ORG}' AND created_at>='{since}'")); out["notes"]["status"]=sql(f"SELECT draft_status FROM daily_note_inputs WHERE org_id='{ORG}' AND created_at>='{since}'")
    since_u=since
    if o.photos: out["photos"]=dict(zip(("n","upload_s","blurry"),sql(f"SELECT count(*),round(extract(epoch FROM max(created_at)-min(created_at)),1),count(*) FILTER(WHERE status='blurry') FROM class_photos WHERE created_at>='{since}' AND org_id='{ORG}'").split("|")))
    for h in ("s1",o.s2):
        raw=ssh(h,f"for c in worker worker-media; do docker logs -t --since {since_u.replace('+00:00','Z')} yuchion-server-$c-1 2>&1 | grep -E 'Task yuchion.[a-z_]+\\[.*(succeeded|raised|retry)' | sed -E 's/^([^ ]+) .*Task yuchion.([a-z_]+)\\[.* (succeeded|raised|retry).*/\\1 \\2 \\3/'; done; echo api $(docker logs --since {since_u.replace('+00:00','Z')} yuchion-server-api-1 2>&1 | grep -c ' HTTP/1')")
        jobs={}; last={}
        for l in raw.splitlines():
            w=l.split()
            if w[0]=="api": jobs["api_requests"]=int(w[1]); continue
            if len(w)==3: k=f"{w[1]}:{w[2]}"; jobs[k]=jobs.get(k,0)+1; last[w[1]]=max(last.get(w[1],0),round(datetime.fromisoformat(w[0][:26]+"+00:00").timestamp()-a,1))
        out[h]=dict(jobs=jobs,last_s=last)
    if rows:
        mid=[r for r in rows if a<=r[0]<b]; ok=[r[1] for r in mid if r[2]==200]; out["screens"]=quant(ok)|dict(per_s=round(len(ok)/(b-a),1),bad={str(k):sum(r[2]==k for r in rows) for k in {r[2] for r in rows}-{200}})
    raws=[p.end() for p in probes]; out["load"]=dict(s1=digest(raws[0],a,b),s2=digest(raws[1],a,b)); out["seconds"]=round(b-a,1); out["bad"]=bad[:10]
    path.write_text(json.dumps(out|dict(rows=rows,probe=raws),ensure_ascii=False)); print("[TEST]",json.dumps(out,ensure_ascii=False))
if __name__=="__main__": main()
