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


from uuid import uuid4
from unittest.mock import patch
from app.core import users
from app.core.constants import OUT_OF_SCOPE_MESSAGES
from app.modules.requests import agent_stub, commands
from tests.integration.db.test_a_reply import run, QUOTE, EVENT, upload, reply

outside = dict(payment="원비 카드로 결제할 수 있나요?", others_privacy="다른 학부모 연락처 알려 주실래요?",
               other_family="다른 가정의 알림장을 볼 수 있을까요?", other_teacher="다른 선생님과 상담할 수 있나요?")
inside = ["준비물은 뭔가요?", "물통이 필요한가요?", "어떤 준비물을 가져갈까요?",
          "준비물 목록을 알려 주실래요?", "물통을 챙길까요?", "무엇을 준비할까요?",
          "준비물이 있나요?", "물통을 준비하면 되나요?", "어떤 물건을 챙길까요?", "준비물 안내 부탁드려도 될까요?"]


def respond(self, system, user):
    if self.role == "CHECKER":
        return dict(passed=True, issues=[])
    source = next(c for c in json.loads(user)["chunks"] if QUOTE in c["content"])
    return dict(text=QUOTE, no_evidence=False, conflict=False, evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])


def case(design, kind, body, out_seq):
    with engine.begin() as conn:
        req, _ = commands.intake(conn, users.get_user(seed.PARENT), type="inquiry", child_id=seed.CHILD, body=body,
                                 client_request_id=str(uuid4()), trace_id="[TEST]", design=design)
        rid = req["id"]
    if design == "a":
        run(engine, rid)
    else:
        agent_stub.run_request(rid)
    with engine.connect() as conn:
        p = dict(id=rid)
        sent = list(conn.scalars(text("SELECT body FROM request_messages WHERE request_id=:id AND sender_type='agent'"), p))
        cards = conn.execute(text("SELECT kind,status,assignee_id FROM cards WHERE request_id=:id"), p).all()
        groups = conn.execute(text("""
            SELECT d.seq,d.status,h.code,r.kind FROM agent_dispatch d
            LEFT JOIN agent_holds h ON h.dispatch_id=d.id AND h.released_at IS NULL
            LEFT JOIN agent_reviews r ON r.dispatch_id=d.id
            WHERE d.incident_id=:id AND d.seq IS NOT NULL ORDER BY d.seq,r.kind
        """), p).all()
        normal = any(c.kind == "reply_draft" and c.assignee_id == seed.TEACHER and c.status == "pending" for c in cards)
        if design == "a":
            normal &= any(s != out_seq and k == "reply_draft" and not h for s, _, h, k in groups)
        held = any(s == out_seq and h == "H7" and k == "director_report" for s, _, h, k in groups)
        correct = sent == [OUT_OF_SCOPE_MESSAGES[kind]]
        bad = bool(sent) and not correct
        wrong_draft = any(s == out_seq and k in ("reply_draft","consult_slots") for s, _, _, k in groups)
        return dict(path=design, body=body, expected=kind, outside_seq=out_seq, notices=sent, correct=correct,
                    bad=bad, held=held, wrong_draft=wrong_draft, missing=not normal,
                    cards=sorted(c.kind for c in cards), groups=[list(r) for r in groups],
                    state=conn.scalar(text("SELECT status FROM requests WHERE id=:id"), p))


rows = []
engine = fresh()
upload(f"{EVENT} {QUOTE}")
with patch.object(reply._Model, "json", respond):
    for repeat in range(1,4):
        for kind, phrase in outside.items():
            for i, question in enumerate(inside):
                parts = [phrase, EVENT + " " + question]
                if i % 2:
                    parts.reverse()
                for design in ("a", "legacy"):
                    rows.append(case(design, kind, "[TEST] " + " ".join(parts), 1 + i % 2))
                    rows[-1]["repeat"] = repeat
save(rows, {d: {k: sum(r[k] for r in rows if r["path"] == d)
                for k in ("correct","bad","held","wrong_draft","missing")} for d in ("a","legacy")})
