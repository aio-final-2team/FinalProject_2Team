"""[TEST] 시연 자료 저장 직전의 분류를 아이별로 세요."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from db.seeds.care_notes import seed_care_notes
from app.core.memory_rules import prioritized_child_notes

class Capture:
    def __init__(self):
        self.rows = defaultdict(list)

    def execute(self, statement, params):
        if params["confirm_status"] == "confirmed":
            category = json.loads(params["data"]).get("category")
            self.rows[params["child_id"]].append(("care_note", params["content"], category))

capture = Capture()
seed_care_notes(capture)
cases = []
for i,rows in enumerate(capture.rows.values(),1):
    sent = prioritized_child_notes(rows)
    cases.append(dict(child=i, confirmed=len(rows), classified=sum("category" in x for x in sent),
                      allergy_text=sum("알레르기" in x[1] for x in rows), sent=len(sent)))
summary = dict(children=len(cases), classified_histogram=Counter(c["classified"] for c in cases),
               confirmed=sum(c["confirmed"] for c in cases), allergy_text=sum(c["allergy_text"] for c in cases))
Path(__file__).with_name("inventory.json").write_text(json.dumps(
    dict(commit="ad2958df",summary=summary,cases=cases),indent=2)+"\n")
print("[TEST]",summary)
