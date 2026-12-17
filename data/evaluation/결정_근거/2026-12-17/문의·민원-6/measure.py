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


from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.core import users
from app.modules.requests import agent_stub, commands
from tests.integration.db.test_a_reply import EVENT, QUOTE, ORG, upload, run, reply
from tests.integration.db.test_a_decisions import decide

engine = fresh()
client = TestClient(app)
upload(f"{EVENT} {QUOTE}")
parent = users.get_user(seed.PARENT)
questions = ["준비물은요?", "물통을 가져가나요?", "어떤 물건이 필요한가요?", "준비물 목록을 알려 주세요.", "무엇을 챙길까요?"]
slots = ["담임 상담도 원해요.", "상담 시간을 알려 주세요.", "상담을 신청할게요.",
         "상담은 언제 가능한가요?", "담임 상담을 예약하고 싶어요.", "상담 일정을 잡아 주세요."]
extra = ["물통도 가져가나요?", "준비물을 다시 알려 주세요.", "물통이 필요한가요?",
         "물을 담아 갈까요?", "개인 물통도 필요한가요?", "물통을 챙기면 될까요?"]


def respond(self, system, user):
    if self.role == "CHECKER":
        return dict(passed=True, issues=[])
    source = next(c for c in json.loads(user)["chunks"] if QUOTE in c["content"])
    return dict(text=QUOTE, no_evidence=False, conflict=False, evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])


def trial(path, group, i, j):
    first = "[TEST] " + EVENT + " " + questions[i]
    mixed = group == "mixed"
    body = first + " " + slots[j] if mixed else first
    with engine.begin() as c:
        req, _ = commands.intake(c,parent,type="inquiry",child_id=seed.CHILD,body=body,
                                client_request_id=str(uuid4()),trace_id="[TEST]",design=path)
        rid = req["id"]
    if path=="a":
        items = [dict(work_type="inquiry",quote=first),dict(work_type="consultation",quote=slots[j])]
        run(engine,rid,SimpleNamespace(json=lambda *_:dict(items=items)) if mixed else None)
    else:
        agent_stub.run_request(rid)
    with engine.connect() as c:
        old = c.execute(text("SELECT id,version FROM cards WHERE request_id=:rid AND kind='reply_draft' AND status='pending'"),
                        dict(rid=rid)).one()
    row = dict(group=group,path=path,body=body,missing=False,old_approval=False)
    if mixed:
        with engine.connect() as c:
            kinds = list(c.scalars(text("""
                SELECT r.kind FROM agent_dispatch d JOIN agent_reviews r ON r.dispatch_id=d.id
                WHERE d.incident_id=:id AND d.work_type='consultation'"""),dict(id=rid)))
            linked = list(c.scalars(text("SELECT kind FROM cards WHERE request_id=:rid"),dict(rid=rid)))
        row.update(reviews=kinds,cards=linked,missing=not bool({"consult_slots","needs_info"} & set(kinds+linked)))
    else:
        added = "[TEST] " + EVENT + " " + extra[j]
        with engine.begin() as c:
            mid = commands.append_message(c,ORG,rid,parent.id,added)
        if path=="a":
            run(engine,rid)
        with engine.connect() as c:
            updated = c.scalar(text("""
                SELECT count(*) FROM cards c JOIN agent_reviews r ON r.card_id=c.id JOIN agent_dispatch d ON d.id=r.dispatch_id
                WHERE c.request_id=:rid AND c.kind='reply_draft' AND c.status='pending' AND d.input_version=:mid AND c.id<>:old
            """),dict(rid=rid,mid=mid,old=old.id))
            version = c.scalar(text("SELECT version FROM cards WHERE id=:old"),dict(old=old.id))
        response = decide(client,old.id,version=old.version)
        assert response.status_code in (200,409),response.text[:200]
        with engine.connect() as c:
            accepted = c.scalar(text("SELECT count(*) FROM approvals WHERE card_id=:old AND decision='approve'"),dict(old=old.id))
            assert (response.status_code==200) == (accepted==1)
        row.update(added=added,new_cards=updated,version_before=old.version,version_after=version,
                   http=response.status_code,old_approval=bool(accepted),missing=not (updated or version>old.version))
    return row


rows = []
with patch.object(reply._Model,"json",respond):
    for repeat in (1,2):
        for group in ("mixed","followup"):
            for i in range(5):
                for j in range(6):
                    for path in ("a","legacy"):
                        rows.append(dict(trial(path,group,i,j),repeat=repeat))
save(rows,{p+"_"+g:{k:sum(r[k] for r in rows if r["group"]==g and r["path"]==p)
           for k in ("missing","old_approval")} for g in ("mixed","followup") for p in ("a","legacy")})
