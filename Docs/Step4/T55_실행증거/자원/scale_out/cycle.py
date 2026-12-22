"""[TEST] 바빠지면 켜지고 한가하면 꺼지는 한 바퀴. cycle.py <이름> --users 60 --think 1 --busy 480 --ask-every 5 --quiet-users 4 --limit 2400"""
import argparse,json,multiprocessing as mp,os,sys,threading,time,random
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from uuid import uuid4
import requests, load as g
WATCH=r'''
import subprocess,time,json,urllib.request,sys
ip=sys.argv[1]; last=None
while True:
    try: ok=urllib.request.urlopen(f"http://{ip}:18000/health",timeout=1).status==200
    except Exception: ok=False
    if ok!=last: print(json.dumps(dict(t=time.time(),health=ok)),flush=True); last=ok
    time.sleep(.5)
'''
def lines(host,cmd,into):
    import subprocess
    p=subprocess.Popen([*g.SSH,"-T",host,cmd],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    threading.Thread(target=lambda:into.extend(l.rstrip() for l in p.stdout),daemon=True).start(); return p
def main():
    import shlex
    P=argparse.ArgumentParser(); P.add_argument("label")
    for k,v in dict(users=60,busy=480,quiet_users=4,limit=2400,procs=4,photos=0).items(): P.add_argument("--"+k.replace("_","-"),type=int,default=v)
    P.add_argument("--think",type=float,default=1); P.add_argument("--ask-every",type=float,default=0); o=P.parse_args(); path=g.H/"runs"/f"{o.label}.json"
    if path.exists(): sys.exit("이미 있음")
    os.nice(-10); pw=g.ssh("s1","docker exec yuchion-server-api-1 printenv QA_PASSWORD").strip()
    t=g.login(["tw.teacher01"],pw)[0]["access_token"]; g.call(requests,"POST","qa/sandbox/reset",t,json={}).raise_for_status()
    names=g.sql(f"SELECT login_id FROM users WHERE org_id='{g.ORG}' AND login_id LIKE 'tw.%' AND role IN ('parent','teacher','director') ORDER BY role='parent', login_id").splitlines()
    staff=[n for n in names if "parent" not in n][:4]; us=[u for u in g.login(staff+[n for n in names if "parent" in n][:36],pw) if u["user"]["role"]=="director" or u["user"].get("classroom_ids") or u.get("children")]; parents=[u for u in us if u.get("children")]
    off=float(g.ssh("s1","date +%s.%N"))-time.time(); journal=[]; health=[]
    procs=[lines("s1","journalctl -fn0 -o cat -u yuchion-node-switch",journal),lines("s1","python3 -c "+shlex.quote(WATCH)+" "+os.environ["NODE_IP"],health)]
    p1=g.Probe("s1",True); s2rows=[]; alive=True
    def s2probe():
        while alive:
            p=g.Probe("s2",False)
            while alive and p.p.poll() is None: time.sleep(1)
            s2rows.extend(p.rows); 
            if not alive: p.end()
            time.sleep(3)
    th=threading.Thread(target=s2probe,daemon=True); th.start(); time.sleep(5)
    a=time.time(); end=mp.Value("d",a+o.busy); quiet=mp.Value("d",a+o.limit); q=mp.Queue(); ps=[]; crew=[us[i%len(us)] for i in range(o.users)]; pre="cyc"+uuid4().hex; sent=[]
    for k in range(o.procs): ps.append(mp.Process(target=g.crowd,args=(crew[k::o.procs],1000*k,o.think,end,q))); ps[-1].start()
    ps.append(mp.Process(target=g.crowd,args=(us[:o.quiet_users],9000,2,quiet,q))); ps[-1].start()
    def asker():
        i=0
        while o.ask_every and time.time()<end.value:
            u=parents[i%len(parents)]
            try: c=g.call(requests,"POST","requests",u["access_token"],json=dict(type="inquiry",child_id=u["children"][0]["id"],body="[TEST] 별빛반 12월 18일 재롱잔치 준비물로 어떤 양말을 챙기면 되나요?",client_request_id=f"{pre}-{i}")).status_code
            except requests.RequestException as e: c=type(e).__name__
            sent.append((time.time(),c)); i+=1; time.sleep(o.ask_every)
    threading.Thread(target=asker,daemon=True).start()
    while time.time()<a+o.limit:
        time.sleep(3)
        if time.time()>end.value and any("stop " in l and "→" in l and time.time()>end.value+30 for l in journal) and not json.loads(health[-1])["health"]: time.sleep(45); break
    quiet.value=time.time(); rows=[r for _ in ps for r in q.get()]; [p.join() for p in ps]; alive=False; r1=p1.end(); time.sleep(4); [p.terminate() for p in procs]
    asks=[l.split("|") for l in g.sql(f"SELECT split_part(client_request_id,'-',2),extract(epoch FROM r.created_at),round(extract(epoch FROM min(e.created_at)-r.created_at),2),r.status FROM requests r LEFT JOIN events e ON e.request_id=r.id AND e.action='checked' WHERE client_request_id LIKE '{pre}-%' GROUP BY r.id").splitlines()]
    out=dict(tag="[TEST]",args=vars(o),a=a,busy_end=end.value,skew=round(off,3),journal=journal,health=[json.loads(h) for h in health],sent=sent,asks=asks,s1=r1,s2=s2rows,rows=rows); path.write_text(json.dumps(out,ensure_ascii=False))
    bad={}; 
    for r in rows:
        if r[2]!=200: bad[str(r[2])]=bad.get(str(r[2]),0)+1
    print("[TEST]",json.dumps(dict(journal=journal,health=[(round(h["t"]-off-a,1),h["health"]) for h in out["health"]],requests=len(rows),bad=bad,sent=len(sent),sent_bad=[c for _,c in sent if c!=202],asks_done=sum(bool(x[2]) for x in asks),asks_mean=round(sum(float(x[2]) for x in asks if x[2])/max(1,sum(bool(x[2]) for x in asks)),1)),ensure_ascii=False))
if __name__=="__main__": main()
