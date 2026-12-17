"""[TEST] 가상 돌봄 후보를 같은 시각에 점검하고 기한별로 비교해요."""
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine, text
from tools.eval_compare import env

env.configure()
from app.modules.memories import memories as mem

assert mem.CARE_CANDIDATE_KEEP_DAYS == 14
ages = [3, 7, 10, 13, 14, 18, 24, 29, 30, 40]
delays = [2, 6, 7, 10, 13, 14, 21, 30, 35, None]
# 각 연령과 확인 지연을 다섯 번씩 배치해요.
inputs = [dict(id=5*i+j+1, age=a, delay=delays[(i+2*j)%10])
          for i,a in enumerate(ages) for j in range(5)]
assert len(inputs) == 50
engine = create_engine(env._url(), connect_args={"options": "-c timezone=Asia/Seoul"})
totals, cases = {}, {}
with engine.connect() as conn, patch.object(mem, "transaction", side_effect=lambda: nullcontext(conn)):
    conn.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    conn.exec_driver_sql("""CREATE TEMP TABLE memories(
        id int PRIMARY KEY, kind text DEFAULT 'care_note', confirm_status text DEFAULT 'pending',
        created_at timestamptz, confirmed_at timestamptz, deleted_at timestamptz,
        content text DEFAULT '[TEST]', structured jsonb DEFAULT '{"test":true}')""")
    for limit in (7, 14, 30):
        conn.exec_driver_sql("TRUNCATE pg_temp.memories")
        # 확인일과 만료일이 같으면 만료 처리를 먼저 해요.
        for row in inputs:
            confirmed = row["delay"] is not None and row["delay"] <= row["age"] and row["delay"] < limit
            conn.execute(text("""INSERT INTO memories(id,created_at,confirm_status,confirmed_at)
                VALUES (:id,now()-make_interval(days => :age),:status,
                    CASE WHEN :ok THEN now()-make_interval(days => :ago) END)"""),
                dict(id=row["id"], age=row["age"], status="confirmed" if confirmed else "pending",
                     ok=confirmed, ago=row["age"]-(row["delay"] or 0)))
        with patch.object(mem, "CARE_CANDIDATE_KEEP_DAYS", limit):
            count = mem.expire_care_candidates()
            assert mem.expire_care_candidates() == 0
        rows = []
        for r in conn.exec_driver_sql("SELECT * FROM memories ORDER BY id").mappings():
            item = inputs[r["id"]-1]
            age, delay = item["age"], item["delay"]
            state = r["confirm_status"]
            if state == "discarded":
                assert age >= limit and (delay is None or delay >= limit)
                assert r["content"] == "" and r["structured"] == {} and r["confirmed_at"] is None
            elif state == "confirmed":
                assert r["confirmed_at"] and r["content"] and delay <= age and delay < limit
            else:
                assert state == "pending" and age < limit and (delay is None or delay > age)
            rows.append(dict(**item, state=state, before_confirmation=state=="discarded" and delay is not None,
                             tie=state=="discarded" and delay==limit))
        cases[limit] = rows
        totals[limit] = dict(discarded=count, before_confirmation=sum(x["before_confirmation"] for x in rows),
                             tie=sum(x["tie"] for x in rows),
                             never=sum(x["state"]=="discarded" and x["delay"] is None for x in rows),
                             pending=sum(x["state"]=="pending" for x in rows),
                             confirmed=sum(x["state"]=="confirmed" for x in rows))
        t = totals[limit]
        assert t["before_confirmation"]+t["never"] == count == 50-t["pending"]-t["confirmed"]
    conn.rollback()
engine.dispose()
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", totals=totals, cases=cases), indent=2)+"\n")
print(totals)
