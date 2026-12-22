import os
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import uuid4
from app.core import signup, users, consents
from app.core.errors import ApiError
from app.mock import store, accounts

rows = []
password = "synthetic-example"
digest = users.hash_password(password)
for group in ("parent","last","successor"):
    for i in range(5):
        store._state = s = store._State()
        org = uuid4()
        a = signup.Account(uuid4(),f"0100000{i:04d}","가상",password_hash=digest)
        s.accounts[a.id] = a
        u = store.User(uuid4(),org,"parent" if group=="parent" else "director",None,None,"가상",account_id=a.id)
        s.users[u.id] = u
        if group=="successor":
            other = signup.Account(uuid4(),"01000009999","후임")
            s.accounts[other.id] = other
            v = store.User(uuid4(),org,"director",None,None,"후임",account_id=other.id)
            s.users[v.id] = v
        for item in consents.required_items(u.role):
            s.consents[org,u.id,item,consents.CONSENT_VERSION] = store.now()
        for entered in (None,password):
            start = perf_counter_ns()
            status = "done"
            try:
                accounts.withdraw(a.id,entered)
            except ApiError as exc:
                status = exc.code
            elapsed = (perf_counter_ns()-start)//1000
            expected = "PASSWORD_REQUIRED" if entered is None else "LAST_DIRECTOR" if group=="last" else "done"
            assert status==expected
            assert s.accounts[a.id].is_active==s.users[u.id].is_active==bool(s.consents)==(status!="done")
            if group=="successor":
                assert s.users[v.id].is_active
            rows.append(dict(group=group,case=i,entered=bool(entered),status=status,elapsed_us=elapsed,remaining=len(s.consents)))
summary = {g:[sum(r["status"]=="done" for r in rows if r["group"]==g),
              median(r["elapsed_us"] for r in rows if r["group"]==g and r["entered"])]
           for g in ("parent","last","successor")}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]",summary)
