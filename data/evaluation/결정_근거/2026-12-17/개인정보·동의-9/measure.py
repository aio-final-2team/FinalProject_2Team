import os
import json
from itertools import product
from pathlib import Path
from app.core.meetups import view

meeting = dict(id=1, classroom_id=1, organizer_id=3, title="모임", place="마당", status="open",
               fixed_slot_id=None, created_at="2026-12-17", slots=[])
users = {1:"가", 2:"나", 3:"다"}
rows = []
for first, second, moved in product(["yes","no",None], ["yes","no",None], [False,True]):
    children = {k: dict(display_name=name, classroom_id=room, guardian_ids=[uid])
                for k,(name, room, uid) in enumerate([("봄",1,1),("여름",1,1),("가을",2 if moved else 1,2),("겨울",2,1)])}
    responses = {k:v for k,v in [(1,first),(2,second)] if v}
    data = view(meeting, children, users, responses)
    expected = (["가(봄, 여름)"] if first=="yes" else []) + (["나(가을)"] if second=="yes" and not moved else [])
    assert set(data)-set(meeting)=={"attendance_count","attendees","notice"}
    assert data["attendees"]==expected and data["attendance_count"]==len(expected)
    rows.append(dict(first=first,second=second,moved=moved,names=data["attendees"],count=data["attendance_count"]))
summary = {m:[sum(r["moved"]==m and r["count"]==i for r in rows) for i in (0,1,2)] for m in (False,True)}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows), indent=2,ensure_ascii=False)+"\n")
print("[TEST]", summary)
