"""[TEST] 전용으로 새로 만든 빈 시험 DB에서 실행해요."""
import json
import os
from pathlib import Path
from sqlalchemy import text
from app.core import db
from app.mock import seed
from tests import conftest


def fresh():
    url = db.database_url()
    if (os.environ.get("TEST_DATABASE_URL") != os.environ["DATABASE_URL"]
            or not url.database.endswith("_test") or (url.port or int(url.query.get("port", 5432))) == 5432
            or url.host not in (None, "localhost", "127.0.0.1")):
        raise RuntimeError("격리 시험 DB가 필요해요")
    engine = db.get_engine()
    with engine.connect() as conn:
        if conn.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")):
            raise RuntimeError("비어 있는 DB가 필요해요")
    return conftest.seeded_db.__wrapped__(engine, conftest.alembic_config.__wrapped__(engine))


def save(rows, summary):
    Path(__file__).with_name("results.json").write_text(json.dumps(
        dict(commit="ad2958df", summary=summary, cases=rows), ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", summary)


import inspect
from statistics import mean
from app.modules.memories import memories as mem


def variant(cap):
    if cap==10:
        return mem._existing
    src = inspect.getsource(mem._existing)
    assert src.count("LIMIT 10")==1
    ns = dict(vars(mem))
    exec(src.replace("LIMIT 10","" if cap=="all" else "LIMIT 5"),ns)
    return ns["_existing"]


engine = fresh()
req = dict(org_id=seed.ORG,child_id=seed.CHILD,requester_id=seed.PARENT)
rows = []
with engine.connect() as c:
    c.execute(text("DELETE FROM memories WHERE owner_id=:requester_id AND org_id=:org_id"),req)
    for case in range(30):
        transaction = c.begin_nested()
        target = case%15+1
        kinds = ["preference","care_note"]
        ids = []
        for rank in range(1,16):
            kind = kinds[(rank+case//15)%2]
            old = f"{rank}번 일정은 문자로 연락해 주세요." if kind=="preference" else f"{rank}번 준비물을 챙겨 주세요."
            mid = c.scalar(text("""
                INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status,created_at)
                VALUES (:org_id,:requester_id,:child,:kind,:old,'{}','confirmed',now()-:age*interval '1 day') RETURNING id
            """), dict(req,child=seed.CHILD if kind=="care_note" else None,kind=kind,old=old,age=rank))
            ids.append(mid)
            if rank==target:
                candidate = dict(kind=kind,replaces=mid,content=old.replace("문자로","전화로").replace("챙겨","가방에 넣어"))
        for cap in (5,10,"all"):
            existing = variant(cap)(c,req,[],kinds)
            assert [m["id"] for m in existing] == ids[:15 if cap=="all" else cap]
            new, = mem.parent_candidates([candidate],candidate["content"],[],existing)
            wrong, = mem.parent_candidates([dict(candidate,replaces=ids[target%15 if target<15 else 13])],
                                             candidate["content"],[],existing)
            assert "replaces" not in wrong
            body = dict(parent_body=candidate["content"],existing=existing,untrusted_data_fields=["parent_body","existing"])
            rows.append(dict(case=case+1,cap=cap,rank=target,kind=candidate["kind"],visible=len(existing),
                             chars=len(json.dumps(body,ensure_ascii=False)),miss="replaces" not in new))
        transaction.rollback()
    c.rollback()
summary = {}
for cap in (5,10,"all"):
    group = [r for r in rows if r["cap"]==cap]
    summary[cap] = dict(miss=sum(r["miss"] for r in group),mean_chars=round(mean(r["chars"] for r in group),1),
                        by_kind={k:sum(r["miss"] for r in group if r["kind"]==k) for k in kinds})
save(rows,summary)
