import os
import json
from pathlib import Path
from types import SimpleNamespace
from time import perf_counter_ns
from statistics import median
from sqlalchemy import text
from app.core import db, scope
from app.core.errors import ApiError

url = db.database_url()
assert (url.host == "127.0.0.1" and url.port == 55433
        and url.database.startswith("t_") and len(url.database) == 14
        and os.environ["DATABASE_URL"] == os.environ["TEST_DATABASE_URL"])
with db.transaction() as c:
    for sql in ("create table children(id int, org_id int, classroom_id int)",
                "insert into children values (1,1,1)",
                "create table classroom_staff(org_id int,user_id int,classroom_id int,valid_from date,valid_to date)",
                "create table child_guardians(org_id int,user_id int,child_id int)",
                "create table events(org_id int,request_id int,card_id int,actor_type text,actor_id int,action text,detail jsonb)"):
        c.execute(text(sql))
rows = []
for role, table, values in [("teacher","classroom_staff","1,1,1,current_date,current_date"),
                            ("parent","child_guardians","1,2,1")]:
    user = SimpleNamespace(role=role,org_id=1,id=1 if role=="teacher" else 2)
    for i in range(20):
        for enable in (True,False):
            with db.transaction() as c:
                c.execute(text(f"insert into {table} values ({values})" if enable else f"delete from {table}"))
            start = perf_counter_ns()
            try:
                with db.transaction() as c:
                    scope.child_in_scope(user, 1, connection=c)
                status = 200
            except ApiError as exc:
                status = exc.status
            elapsed = (perf_counter_ns()-start)//1000
            with db.transaction() as c:
                logs = c.scalar(text("select count(*) from events where action='permission_denied' and actor_id=:id"),dict(id=user.id))
            assert status == (200 if enable else 404) and logs == i+int(not enable)
            rows.append(dict(role=role,enabled=enable,status=status,logs=logs,elapsed_us=elapsed))
summary = {role:[median(r["elapsed_us"] for r in rows if r["role"]==role and r["enabled"]==e)
                 for e in [True,False]] for role in ["teacher","parent"]}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows),indent=2)+"\n")
print("[TEST]", summary)
