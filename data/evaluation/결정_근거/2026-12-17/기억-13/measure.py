"""[TEST] 같은 기준으로 현행 사유 필터와 모든 사유를 허용한 가정의 길이를 재요."""
from contextlib import nullcontext
from datetime import date
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import patch
from sqlalchemy import create_engine, text
import os
from sqlalchemy.engine import make_url

from app.modules.memories import memories, saved_answers
from app.modules.documents import answer
from agents.graphs.answer import write_answer


class Captured(Exception):
    pass


class Capture:
    def json(self, system, user):
        self.system, self.user = system, user
        raise Captured


def collect(n, expected):
    spy = Capture()
    start = perf_counter_ns()
    refs = answer.references(dict(org_id=1, teacher_id=1, requester_id=2, child_id=3))
    try:
        write_answer("등원 시간은 언제인가요?", [dict(id="1", content="등원은 오전 아홉 시예요.")],
                     spy, spy, **refs, today=date(2026,12,17), reply_card=True)
    except Captured:
        end = perf_counter_ns()
    rules = json.loads(spy.user)["memories"]
    assert len(rules) == expected and all(r["kind"]=="rule" for r in rules)
    return dict(ready_ms=round((end-start)/1e6,4), received=len(rules),
                rule_chars=sum(len(r["content"]) for r in rules), user_chars=len(spy.user),
                system_chars=len(spy.system), total_chars=len(spy.user)+len(spy.system))


def checked_url():
    value = os.environ["TEST_DATABASE_URL"]
    url = make_url(value)
    assert url.host == "127.0.0.1" and url.port == 55433 and url.database.startswith("t_")
    assert os.environ["DATABASE_URL"] == value
    return value


def test_measure():
    results = []
    labels = answer.REJECTION_REASON_LABELS
    codes = sorted(labels.keys()-{"slot_unavailable","room_unavailable"})
    assert len(codes)==6
    with (create_engine(checked_url()).connect() as c,
          patch.object(answer,"transaction",lambda: nullcontext(c)),
          patch.object(memories,"load_tones",side_effect=lambda *args: []),
          patch.object(memories,"load_preferences",return_value=[]),
          patch.object(memories,"load_child_notes",return_value=[]),
          patch.object(saved_answers,"find_saved_answer",return_value=None)):
        c.exec_driver_sql("SET LOCAL search_path TO pg_temp")
        c.exec_driver_sql("""CREATE TEMP TABLE memory_rules(id serial, org_id int default 1,
            owner_id int default 1, reason_code text, rule_text text, rule_json jsonb default '{}',
            status text default 'active', created_at timestamptz default now())""")
        ddl = Path("apps/api/migrations/sql/0001_initial.sql").read_text()
        idx = ddl.index("CREATE UNIQUE INDEX memory_rules_one_open")
        c.exec_driver_sql(ddl[idx:ddl.index(";",idx)])
        for n in (5,6,20,50):
            c.exec_driver_sql("TRUNCATE memory_rules")
            extras = {f"test_{i}":"가상 사유" for i in range(6,n)}
            selected = codes[:n]+list(extras)
            c.execute(text("INSERT INTO memory_rules(reason_code,rule_text) VALUES (:code,:body)"),
                      [dict(code=code,body=f"{i:02d} 등원 안내에는 확인한 시각을 먼저 적어요.") for i,code in enumerate(selected,1)])
            assert len(memories.active_rules(c,1,1)) == n
            for expanded in (False,True):
                with patch.object(answer, "REJECTION_REASON_LABELS", {**labels,**extras} if expanded else labels):
                    expected = n if expanded else min(6,n)
                    collect(n,expected)
                    runs = [collect(n,expected) for _ in range(11)]
                    summary = median(r["ready_ms"] for r in runs)
                    print(n, expanded, runs[0],summary,flush=True)
                    results.append(dict(active=n, expanded=expanded, codes=selected, runs=runs, median_ms=summary))
    Path(__file__).with_name("results.json").write_text(json.dumps(dict(commit="ad2958df", database="shared-server-per-run", model_calls=0, results=results), indent=2)+"\n")
