import os
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from sqlalchemy import text
from app.core import db, sms
from app.modules.consents import consents as service

url = db.database_url()
assert (url.host == "127.0.0.1" and url.port == 55433
        and url.database.startswith("t_") and len(url.database) == 14
        and os.environ["DATABASE_URL"] == os.environ["TEST_DATABASE_URL"]) and sms.settings.sms_provider=="mock"
with db.transaction() as c:
    for sql in ("create table users(id int,org_id int,account_id int)",
                "create table accounts(id int,phone text)",
                "create table events(org_id int,actor_type text,actor_id int,action text,detail jsonb)",
                """create table user_consents(id serial,org_id int,user_id int,item text,terms_version text,
                   agreed_at timestamptz default now(),unique(org_id,user_id,item,terms_version))"""):
        c.execute(text(sql))
rows = []
items = service.rules.required_items("parent")
version = service.CONSENT_VERSION
for group, case in enumerate(["new","renew","repeat","no_phone"]):
    for i in range(10):
        uid = group*10+i+1
        user = SimpleNamespace(id=uid,org_id=1,role="parent")
        with db.transaction() as c:
            c.execute(text("insert into users values (:n,1,:n)"),dict(n=uid))
            if case!="no_phone":
                c.execute(text("insert into accounts values (:n,:p)"),dict(n=uid,p=f"0100000{uid:04d}"))
            if case in ("renew","repeat"):
                c.execute(text("insert into user_consents(org_id,user_id,item,terms_version) values(1,:n,:k,:v)"),
                          [dict(n=uid,k=item,v=version if case=="repeat" else "previous") for item in items])
        with patch.object(sms,"send",wraps=sms.send) as send:
            result = service.agree(user,items,version)
        with db.transaction() as c:
            events = c.execute(text("select detail from events where actor_id=:n and action='consent_agreed'"),dict(n=uid)).scalars().all()
        assert result["complete"] and len(events)==int(case!="repeat")
        assert send.call_count==sum(e.get("guardian_notice")=="sms" for e in events)==int(case in ("new","renew"))
        rows.append(dict(case=case,events=len(events),sms=send.call_count,complete=result["complete"]))
summary = {k:[sum(t[m] for t in rows if t["case"]==k) for m in ("events","sms")] for k in ("new","renew","repeat","no_phone")}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]", summary)
