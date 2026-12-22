"""[TEST] 소스 문자열만 검사하고 SQL은 실행하지 않아요."""
import json
from pathlib import Path
from tests.unit.test_a_ownership import sql_violations

cases = [
    ("cards/card.py","save","UPDATE cards SET version=2"),
    ("requests/main.py","save","INSERT INTO requests(id) VALUES (1)"),
    ("photos/main.py","remove","DELETE FROM class_photos"),
    ("orchestration/store.py","save","UPDATE agent_dispatch SET attempt=2"),
    ("daily_notes/main.py","save","UPDATE daily_notes SET status='draft'"),
    ("meetups/main.py","remove","DELETE FROM class_meetups"),
    ("consultations/main.py","save","UPDATE rooms SET name='A'"),
    ("requests/agent_stub.py","new_card","INSERT INTO cards(id) VALUES(1)"),
    ("documents/answer.py","save_legacy_metadata","UPDATE cards SET version=2"),
    ("daily_notes/notes.py","send","UPDATE cards SET version=2"),
    ("requests/main.py","save","UPDATE cards SET version=2"),
    ("cards/main.py","save","INSERT INTO requests(id) VALUES(1)"),
    ("documents/main.py","remove","DELETE FROM class_photos"),
    ("orchestration/review_actions.py","save","UPDATE agent_dispatch SET attempt=2"),
    ("requests/agent_stub.py","new_card","UPDATE cards SET version=2"),
    ("documents/answer.py","other","UPDATE cards SET version=2"),
    ("daily_notes/notes.py","send","UPDATE cards SET version=2; UPDATE cards SET version=3"),
    ("requests/main.py","save",'UPDATE "public"."cards" SET version=2'),
    ("requests/main.py","save","UPDATE /* batch */ cards SET version=2"),
    ("requests/main.py","save","UPDATE ONLY cards SET version=2"),
]
rows = []
for i,(path,func,sql) in enumerate(cases):
    source = f"def {func}():\n    execute({sql!r})"
    flags = list(sql_violations(path,source))
    rows.append(dict(path=path,source=source,forbidden=i>=10,flags=flags))
summary = dict(allowed=10, forbidden=10, false_positive=sum(bool(r["flags"]) for r in rows[:10]),
               missed=sum(not r["flags"] for r in rows[10:]))
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2)+"\n")
print("[TEST]",summary)
