"""[TEST] A판 대화 조회부터 첫 작성 입력까지의 기준값을 재요."""
from datetime import date
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from sqlalchemy import create_engine, text
import os
from sqlalchemy.engine import make_url

from app.modules.requests import redraft, supervisor
from agents.graphs.answer import write_answer


class Captured(Exception):
    pass


class Capture:
    def json(self, system, user):
        self.system, self.user = system, user
        raise Captured


def collect(conn, n, messages):
    spy = Capture()
    start = perf_counter_ns()
    dialogue, rows = redraft.conversation(conn, dict(org_id=1, id=1), input_version=n)
    read = perf_counter_ns()
    body = supervisor.safe_body(dialogue)
    try:
        write_answer(body, [dict(id="1", content="등원은 오전 아홉 시예요.")],
                     spy, spy, today=date(2026, 12, 17), reply_card=True)
    except Captured:
        end = perf_counter_ns()
    payload = json.loads(spy.user)
    assert len(rows) == n and dialogue == "\n".join(messages)
    return dict(read_ms=round((read-start)/1e6, 4), ready_ms=round((end-start)/1e6, 4),
                dialogue_chars=len(dialogue), question_chars=len(payload["question"]),
                user_chars=len(spy.user), system_chars=len(spy.system),
                total_chars=len(spy.user)+len(spy.system),
                latest_present=messages[-1] in payload["question"])


def checked_url():
    value = os.environ["TEST_DATABASE_URL"]
    url = make_url(value)
    assert url.host == "127.0.0.1" and url.port == 55433 and url.database.startswith("t_")
    assert os.environ["DATABASE_URL"] == value
    return value


def test_measure():
    results = []
    with create_engine(checked_url()).connect() as c:
        c.exec_driver_sql("SET LOCAL search_path TO pg_temp")
        c.exec_driver_sql("CREATE TEMP TABLE users(id int, org_id int, role text)")
        c.exec_driver_sql("INSERT INTO users VALUES (1,1,'teacher'),(2,1,'parent')")
        c.exec_driver_sql("""CREATE TEMP TABLE request_messages(id int primary key, org_id int default 1,
          request_id int default 1, sender_type text default 'user', sender_id int, body text,
          created_at timestamptz default now())""")
        for n in (10, 100, 1000):
            c.exec_driver_sql("TRUNCATE request_messages")
            messages = [f"{i:04d} " + ("등원 시간을 안내해 드릴게요." if i%2 else "내일 등원 시간도 같나요?")
                        for i in range(1, n)] + [f"{n:04d} 정정해요. 모레 등원 시간은 언제인가요?"]
            c.execute(text("INSERT INTO request_messages(id,sender_id,body) VALUES (:i,:s,:b)"),
                      [dict(i=i, s=1 if i%2 else 2, b=m) for i,m in enumerate(messages,1)])
            collect(c,n,messages)
            runs = [collect(c,n,messages) for _ in range(11)]
            summary = {k: median(r[k] for r in runs) for k in ("read_ms","ready_ms")}
            print(n, runs[0], summary, flush=True)
            results.append(dict(messages=n, runs=runs, medians=summary))
    Path(__file__).with_name("results.json").write_text(json.dumps(dict(commit="ad2958df", database="shared-server-per-run", model_calls=0, results=results), indent=2)+"\n")
