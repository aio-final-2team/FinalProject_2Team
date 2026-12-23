"""[TEST] 배포하는 동안 화면(1초 30건)·로그인(1건)·웹 첫 화면(2건)을 계속 보내고 답을 하나하나 적는다.
  FRONT_URL=앞단 WEB_URL=웹 SSH_CONFIG=ssh설정 python3 deploy_load.py <이름> <초>   배포가 끝나면 runs/<이름>.done을 만들어 멈춘다."""
import json,sys,threading,time
from pathlib import Path
import os
H=Path(__file__).resolve().parent; sys.path.insert(0,str(H.parent/"scale_out"))
import requests
import load as g
name,seconds=sys.argv[1],float(sys.argv[2]); rows=[]; stop=threading.Event()
pw=g.ssh("s1","docker exec yuchion-server-api-1 printenv QA_PASSWORD").strip(); us=g.login(["tw.teacher01","tw.parent01","tw.director01"],pw)
def loop(kind,every,f):
    with requests.Session() as c:
        while not stop.is_set():
            s=time.time()
            try: code=f(c)
            except requests.RequestException as e: code=type(e).__name__
            rows.append((round(s,2),kind,code,round(time.time()-s,3))); stop.wait(max(0,every-(time.time()-s)))
def get(u,p): return lambda c: g.call(c,"GET",p,u["access_token"]).status_code
ts=[threading.Thread(target=loop,args=("화면",.2,get(u,p))) for u in us for p in g.screens(u)[-2:]]
ts+=[threading.Thread(target=loop,args=("로그인",1,lambda c:g.call(c,"POST","auth/login",json=dict(login_id="tw.parent01",password=pw)).status_code)),
     threading.Thread(target=loop,args=("웹",.5,lambda c:c.get(os.environ["WEB_URL"],timeout=60).status_code))]
a=time.time(); [t.start() for t in ts]; end=H/"runs"/f"{name}.done"
while time.time()<a+seconds and not end.exists(): time.sleep(.5)
time.sleep(8); stop.set(); [t.join() for t in ts]
(H/"runs"/f"{name}.json").write_text(json.dumps(dict(start=a,rows=rows),ensure_ascii=False)); print("[TEST]",name,len(rows),"건 중 실패",sum(r[2]!=200 for r in rows))
