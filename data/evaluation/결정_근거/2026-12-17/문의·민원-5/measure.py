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


from unittest.mock import patch
from tests.integration.db.test_a_reply import EVENT, QUOTE, ORG, upload, start, run, reply, cards, dispatches

engine = fresh()
upload(f"{EVENT} {QUOTE}")
rows = []


def respond(self, system, user):
    if self.role == "CHECKER":
        return dict(passed=True, issues=[])
    source = next(c for c in json.loads(user)["chunks"] if QUOTE in c["content"])
    evidence = [] if mode == "missing" else [dict(chunk_id=source["chunk_id"], quote=QUOTE)]
    return dict(text="", no_evidence=mode != "conflict", partial=mode == "partial", conflict=mode == "conflict",
                facts=[dict(text="물통을 준비해 주세요.", evidence=evidence)] if mode == "partial" else [],
                evidence=evidence, unanswered=[unknown])


for mode in ("partial","missing","conflict"):
    for unknown in ("출발 시각","도착 시각","점심 메뉴","견학 장소","옷차림"):
        for ending in ("알려 주세요.","궁금해요.","확인해 주세요.","안내 부탁드려요."):
            body = f"[TEST] {EVENT} 준비물과 {unknown} {ending}"
            with engine.begin() as conn:
                rid = start(conn, body=body)
            with patch.object(reply._Model, "json", respond):
                run(engine, rid)
            with engine.connect() as c:
                item, = [r for r in dispatches(c, rid) if r["seq"]]
                review, = cards.reviews(c, ORG, item["id"])
                card = cards.get_card(c, ORG, review["card_id"])
                assert card["status"] == "pending"
                body_out = card["draft"]["text"]
                quotes = list(c.scalars(text("SELECT quote FROM card_evidence WHERE card_id=:id"), dict(id=card["id"])))
                held = c.scalar(text("SELECT count(*) FROM agent_holds WHERE dispatch_id=:id AND code='H3' AND released_at IS NULL"), dict(id=item["id"]))
                rows.append(dict(mode=mode, body=body, draft=body_out, quotes=quotes, status=item["status"],
                                 matched="물통" in body_out and quotes==[QUOTE], marked=unknown in body_out,
                                 empty=not body_out, h3=held==1 and item["status"]=="held"))
save(rows, {m:{k:sum(r[k] for r in rows if r["mode"]==m) for k in ("matched","marked","empty","h3")}
            for m in ("partial","missing","conflict")})
