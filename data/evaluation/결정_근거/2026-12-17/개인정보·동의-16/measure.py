import os
import json
from pathlib import Path
from datetime import datetime,timedelta,timezone
from unittest.mock import patch
from sqlalchemy import text
from app.core import db
from app.maintenance import after_restore as restore

url = db.database_url()
assert (url.host == "127.0.0.1" and url.port == 55433
        and url.database.startswith("t_") and len(url.database) == 14
        and os.environ["DATABASE_URL"] == os.environ["TEST_DATABASE_URL"])
assert restore.MARGIN==timedelta(minutes=10)
backup = datetime(2026,12,17,tzinfo=timezone.utc)
rows = []
with db.transaction() as c:
    c.execute(text("create temp table events(id int,org_id int,actor_type text,actor_id uuid,agent_name text,action text,detail jsonb,created_at timestamptz)"))
    c.execute(text("create temp table purged_orgs(org_id int,purged_at timestamptz,counts jsonb)"))
    for table in ("feed_posts","memories","feed_comments","daily_records","accounts"):
        c.execute(text(f"create temp table {table}(id int,org_id int,deleted_at timestamptz,body text)"))
    for minutes in (0,10,20):
        for index,delta in enumerate([-21,-20,-19,-11,-10,-9,-1,0,1,5],1):
            c.execute(text("truncate daily_records"))
            c.execute(text("insert into daily_records values (1,1,:d,''),(2,1,:old,'')"),
                      dict(d=backup+timedelta(minutes=delta),old=backup-timedelta(minutes=2)))
            with patch.object(restore,"MARGIN",timedelta(minutes=minutes)):
                data = restore.export(c,backup)
            c.execute(text("update daily_records set deleted_at=null,body='sample' where id=1"))
            first = restore.apply(c,data)["records_deleted"]
            second = restore.apply(c,data)["records_deleted"]
            missed = c.scalar(text("select count(*) from daily_records where body='sample'"))
            ids = [r["id"] for r in data["records_deleted"]]
            assert first+missed==1 and second==0 and first==int(delta > -minutes)
            rows.append(dict(margin_min=minutes,case=index,offset_min=delta,ids=ids,already_exported=int(2 in ids),
                             applied=first,missed=missed,applied_again=second))
summary = {m:[sum(t[k] for t in rows if t["margin_min"]==m) for k in ("missed","already_exported","applied","applied_again")]
           for m in (0,10,20)}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]",summary)
