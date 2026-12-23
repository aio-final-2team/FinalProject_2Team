"""[TEST] 추가 서버를 켜는 기준 비교. threshold.py <이름> : 화면 여는 사람을 단계로 늘렸다 줄이고 문의를 5초마다 한 건 넣는다.
고르는 규칙(재기 전에 고정): 화면 p95 286ms와 문의 평균 21.0초를 지키는 기준 가운데 추가 서버를 켜 둔 시간이 가장 짧은 것."""
import json,multiprocessing as mp,os,sys,threading,time; sys.dont_write_bytecode=True
import requests, load as g, shlex
from uuid import uuid4
from cycle import WATCH, lines
STEPS=[int(x) for x in os.environ.get("STEPS","60,120,180,240,300,240,120,30").split(",")]; EACH=float(os.environ.get("EACH","45")); THINK=float(os.environ.get("THINK","1"))
def crowd(users,first,i,steps,a,q):  # i번째 사람은 자기 차례(단계 인원 > i)일 때만 화면을 연다
    from concurrent.futures import ThreadPoolExecutor
    import random
    def one(k,u):
        n=i+4*k; rng=random.Random(n); paths=g.screens(u); rows=[]
        with requests.Session() as c:
            while (t:=time.time()-a)<len(steps)*EACH:
                if t<0 or steps[int(t//EACH)]<=n: time.sleep(.5); continue
                s=time.time()
                try: code=g.call(c,"GET",rng.choice(paths),u["access_token"]).status_code
                except requests.RequestException as e: code=type(e).__name__
                e=time.time(); rows.append((round(s-a,2),round((e-s)*1000,1),code)); time.sleep(max(0,THINK*(.5+rng.random())-(e-s)))
        return rows
    with ThreadPoolExecutor(len(users)) as p: q.put([r for rows in p.map(one,range(len(users)),users) for r in rows])
def main():
    path=g.H/"runs/threshold"/f"{sys.argv[1]}.json"; path.parent.mkdir(parents=True,exist_ok=True); assert not path.exists(); os.nice(-10)
    pw=g.ssh("s1","docker exec yuchion-server-api-1 printenv QA_PASSWORD").strip(); t=g.login(["tw.teacher01"],pw)[0]["access_token"]; g.call(requests,"POST","qa/sandbox/reset",t,json={}).raise_for_status()
    names=g.sql(f"SELECT login_id FROM users WHERE org_id='{g.ORG}' AND login_id LIKE 'tw.%' AND role IN ('parent','teacher','director') ORDER BY role='parent', login_id").splitlines()
    us=[u for u in g.login([n for n in names if "parent" not in n][:4]+[n for n in names if "parent" in n][:36],pw) if u["user"]["role"]=="director" or u["user"].get("classroom_ids") or u.get("children")]; parents=[u for u in us if u.get("children")]
    skew=float(g.ssh("s1","date +%s.%N"))-time.time(); journal=[]; health=[]
    procs=[lines("s1","journalctl -fn0 -o cat -u yuchion-node-switch",journal),lines("s1","python3 -c "+shlex.quote(WATCH)+" "+os.environ["NODE_IP"],health)]; probe=g.Probe("s1",True); time.sleep(5)
    a=time.time()+3; q=mp.Queue(); crew=[us[i%len(us)] for i in range(max(STEPS))]; ps=[mp.Process(target=crowd,args=(crew[i::4],0,i,STEPS,a,q)) for i in range(4)]; [p.start() for p in ps]; pre="thr"+uuid4().hex; sent=[]; end=a+len(STEPS)*EACH
    def asker():
        i=0
        while time.time()<end-30:
            u=parents[i%len(parents)]
            try: c=g.call(requests,"POST","requests",u["access_token"],json=dict(type="inquiry",child_id=u["children"][0]["id"],body="[TEST] 별빛반 12월 18일 재롱잔치 준비물로 어떤 양말을 챙기면 되나요?",client_request_id=f"{pre}-{i}")).status_code
            except requests.RequestException as e: c=type(e).__name__
            sent.append(c); i+=1; time.sleep(5)
    if os.environ.get("ASKS","1")=="1": threading.Thread(target=asker,daemon=True).start()
    rows=[r for _ in ps for r in q.get()]; [p.join() for p in ps]
    while time.time()<end+240 and any("start i-" in l and "→" in l for l in journal) and not any("stop i-" in l and "→" in l for l in journal): time.sleep(2)
    raw=probe.end(); time.sleep(3); [p.terminate() for p in procs]
    asks=[float(x) for x in g.sql(f"SELECT round(extract(epoch FROM min(e.created_at)-r.created_at),2) FROM requests r JOIN events e ON e.request_id=r.id AND e.action='checked' WHERE client_request_id LIKE '{pre}-%' GROUP BY r.id,r.created_at").splitlines()]
    from datetime import datetime
    def at(word):
        for l in journal:
            if word in l and "→" in l: return round(datetime.strptime(l.split()[0],"%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=g.KST).timestamp()-skew-a,1)
    ok=[r[1] for r in rows if r[2]==200]; cpu=[[round(y["t"]-a),g.pct(x,y)] for x,y in zip(raw,raw[5:])]
    out=dict(name=sys.argv[1],steps=STEPS,each=EACH,think=THINK,screens=g.quant(ok)|dict(bad=len(rows)-len(ok)),per_step=[dict(users=s,per_s=round(sum(i*EACH<=r[0]<(i+1)*EACH for r in rows)/EACH,1),p95=g.quant([r[1] for r in rows if r[2]==200 and i*EACH<=r[0]<(i+1)*EACH]).get("p95"),cpu=max([c for t,c in cpu if i*EACH+15<=t<(i+1)*EACH] or [0])) for i,s in enumerate(STEPS)],
             asks=g.quant(asks)|dict(sent=len(sent),mean=round(sum(asks)/max(1,len(asks)),1)),on_at=at("start i-"),off_at=at("stop i-"),up=[[round(h["t"]-skew-a,1),h["health"]] for h in map(json.loads,health)])
    path.write_text(json.dumps(out|dict(journal=journal,rows=rows,asks_s=asks,probe=raw),ensure_ascii=False)); print("[TEST]",json.dumps(out,ensure_ascii=False))
if __name__=="__main__": main()
