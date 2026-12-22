"""[TEST] 상담 입력에 쓰는 시간과 문의에 넘길 선호 목록을 별도로 세요."""
import inspect
import json
from pathlib import Path

from sqlalchemy import create_engine, text
from tools.eval_compare import env

env.configure()
from app.modules.memories import memories as mem
from app.modules.consultations.slots import preferred_or_memory

def loader(cap):
    if cap == 5:
        return mem.load_preferences
    src = inspect.getsource(mem.load_preferences)
    assert src.count("LIMIT 5") == 1
    namespace = vars(mem).copy()
    exec(src.replace("LIMIT 5", "LIMIT 1" if cap == 1 else ""), namespace)
    return namespace["load_preferences"]

other = ["문자 연락", "짧은 안내", "준비물 목록", "사진 안내", "준비물 미리 공지",
         "모바일 신청", "글로 된 설명", "월별 안내", "개별 연락"]
old = ("오후 6시 이후 상담을 원해요.", {"after":"18:00"})
new = ("앞으로 오후 4시 이후 상담을 원해요.", {"after":"16:00"})
cancel = ("이제 상담 시간은 언제든 괜찮아요.", {})
filler = [(s+" 방식을 선호해요.", {}) for s in other]
samples, rows, summary = [], [], []
engine = create_engine(env._url())
with engine.connect() as c:
    c.exec_driver_sql("SET LOCAL search_path TO pg_temp")
    c.exec_driver_sql("""CREATE TEMP TABLE memories(id serial, org_id int default 1, owner_id int,
        kind text default 'preference', child_id uuid, content text, structured jsonb,
        created_at timestamptz, deleted_at timestamptz, confirm_status text default 'confirmed')""")
    for group in ("explicit","replaced","unlinked"):
        for rank in range(1,11):
            owner = len(samples)+1
            explicit = {"after":"16:00"} if group=="explicit" else None
            history = filler.copy()
            history.insert(rank-1, new if group=="replaced" else old)
            if group == "replaced":
                history.append(old)
            if group == "unlinked":
                history.insert(0,cancel)
            ids = []
            for age,(msg,data) in enumerate(history,1):
                ids.append(c.scalar(text("""INSERT INTO memories(owner_id,content,structured,created_at)
                    VALUES(:owner,:msg,CAST(:data AS jsonb),now()-make_interval(days => :age)) RETURNING id"""),
                    dict(owner=owner, msg=msg, data=json.dumps(data), age=age)))
            if group == "replaced":
                mem._supersede(c,ids[-1],ids[rank-1])
            samples.append(dict(owner=owner, group=group, explicit=explicit, history=history,
                                linked=group=="replaced", rank=rank))
    for cap in (1,5,"all"):
        load = loader(cap)
        for repeat in (1,2,3):
            for sample in samples:
                owner, group = sample["owner"], sample["group"]
                values = load(c,1,owner)
                actual = preferred_or_memory(sample["explicit"],values)
                sent = [v["content"] for v in values]
                assert all("superseded_by" not in v["structured"] for v in values)
                if group == "explicit":
                    assert actual == sample["explicit"]
                if group == "replaced":
                    assert old[0] not in sent
                rows.append(dict(owner=owner, group=group, repeat=repeat, cap=cap, inquiry=sent,
                    consultation=actual, old_input=old[0] in sent, reused=actual==old[1],
                    missed_new=group=="replaced" and actual!=new[1]))
            batch = [r for r in rows if r["cap"]==cap and r["repeat"]==repeat]
            assert len(batch)==30
            summary.append(dict(cap=cap,repeat=repeat,**{k:sum(r[k] for r in batch)
                                                       for k in ("old_input","reused","missed_new")}))
    c.rollback()
engine.dispose()
Path(__file__).with_name("results.json").write_text(json.dumps(dict(commit="ad2958df",summary=summary,
    cases=samples,runs=rows),ensure_ascii=False,indent=2)+"\n")
print("[TEST]",summary)
