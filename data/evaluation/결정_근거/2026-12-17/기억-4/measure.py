"""[TEST] 알림장 작성 직전의 입력만 읽어요."""
import inspect
import json
from pathlib import Path
from statistics import mean
from agents.graphs.daily_note import write
from app.core import memory_rules as rules


class Capture:
    def json(self, system, user):
        self.notes = json.loads(user)["care_notes"]
        self.chars = len(user)
        return dict(child="",requests=[])


def variant(cap):
    if cap == 5:
        return rules.prioritized_child_notes
    src = inspect.getsource(rules.prioritized_child_notes)
    assert src.count("len(recent) < 5") == 1
    ns = dict(vars(rules))
    exec(src.replace("len(recent) < 5", "True" if cap=="all" else "len(recent) < 10"), ns)
    return ns["prioritized_child_notes"]


rows = []
topics = ["색종이", "그림책", "크레파스", "손수건", "여벌옷", "물통", "간식통", "실내화", "모자", "우산",
          "수건", "칫솔", "스케치북", "앞치마", "가방"]
for i in range(30):
    normal = [("care_note",f"{name} 보관 위치를 확인해 주세요.",None) for name in topics]
    rank = i%15+1
    relevant = normal[rank-1][1]
    count = (0,1,2,4,8,12)[i//5]
    special = [("care_note",f"돌봄 확인 항목 {n+1}을 살펴 주세요.",rules.CARE_NOTE_CATEGORIES[n%4]) for n in range(count)]
    payload = dict(note_date="2026-12-17",activities="[TEST] 소지품을 정리했어요.")
    for cap in (5,10,"all"):
        select = variant(cap)
        for repeat in (1,2,3):
            child = dict(display_name=f"가상{i+1}",memo=f"{topics[rank-1]} 정리를 도왔어요.",
                         care_notes=select(normal+special))
            capture = Capture()
            write(capture,payload,child,[])
            texts = [note["content"] for note in capture.notes]
            assert texts[:count]==[s[1] for s in special]
            rows.append(dict(child=i+1,repeat=repeat,cap=cap,rank=rank,classified=count,
                             classified_sent=sum("category" in n for n in capture.notes),chars=capture.chars,
                             needed=relevant,miss=relevant not in texts))
summary = {}
for cap in (5,10,"all"):
    group = [r for r in rows if r["cap"]==cap]
    summary[cap] = dict(miss=sum(r["miss"] for r in group),mean_chars=round(mean(r["chars"] for r in group),1),
                        classified=sum(r["classified_sent"] for r in group),
                        per_repeat=[sum(r["miss"] for r in group if r["repeat"]==n) for n in (1,2,3)])
Path(__file__).with_name("results.json").write_text(json.dumps(
    dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2)+"\n")
print("[TEST]",summary)
