import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from fastapi.testclient import TestClient
from app.main import app
from app.mock import seed
from tests.integration.api.test_care_requests import create, decide, events, notices, BASE, care_backend


def test_order(client,parent,teacher,care_backend):
    out=[]
    for kind in ("medication","pickup"):
        fields={} if kind=="medication" else dict(pickup_guardian_id=None,pickup_name="[TEST] 조모",pickup_relation="조모")
        for order in ("edit","finish","race","race","race"):
            rid=create(client,parent,kind,**fields).json()["request"]["id"]
            url=f"{BASE}/requests/{rid}"
            def act(action,v):
                return decide(client,teacher,rid,action,version=v).status_code
            def count():
                return len(notices(care_backend,rid)),len(events(care_backend,rid))
            def repeat(action,v):
                assert act(action,v)==200
                before=count()
                assert act(action,v)==200
                assert before==count()
            repeat("confirm",1)
            gate=Barrier(2)
            def send(edit):
                with TestClient(app) as http:
                    if order=="race":
                        gate.wait(timeout=60)
                    if edit:
                        return http.post(url+"/messages",headers=parent,json={"body":"[TEST] 변경"}).status_code
                    return http.post(url+"/care-decisions",headers=teacher,json={"decision":"complete","version":1}).status_code
            if order=="race":
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a,b=pool.submit(send,True),pool.submit(send,False)
                    edit,done=a.result(),b.result()
            elif order=="edit":
                edit,done=send(True),send(False)
            else:
                done,edit=send(False),send(True)
            stale=sum(e["detail"].get("care_decision")=="complete" and e["detail"]["version"]==1
                      for e in events(care_backend,rid)) if edit==201 else 0
            if edit==201:
                assert done==409
                repeat("confirm",2)
            else:
                assert done==200 and edit==409
            repeat("complete",2 if edit==201 else 1)
            entries=notices(care_backend,rid)
            out.append(dict(kind=kind,order=order,message=edit,completion=done,stale=stale,
                            completed_notices=sum(n["kind"]=="completed" for n in entries),
                            duplicate_keys=len(entries)-len({n["dedupe_key"] for n in entries}),
                            director=sum(str(n["recipient_id"])==str(seed.DIRECTOR) for n in entries)))
    Path("s14.json").write_text(json.dumps(out,indent=2))
