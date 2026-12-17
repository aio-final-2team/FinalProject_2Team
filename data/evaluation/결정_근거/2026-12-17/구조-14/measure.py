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


from datetime import timedelta
from statistics import mean
from unittest.mock import patch
from agents.graphs import dispatch as graph
from app.core import jobs
from app.modules.orchestration import entry, store
from tests.integration.db.test_a_reply import start, run, dispatches


def case(minutes, phase):
    with engine.begin() as conn:
        rid = start(conn, body="[TEST] 준비물은? 출발 시간은?")
    lost, published = [], []
    original = graph._save

    def interrupt(ports, event, claim, result, inputs):
        if result.item.seq == 1:
            return original(ports, event, claim, result, inputs)
        lost.append((claim, result))

    def draft(self, event, item, sources):
        return entry._manual(item, "[TEST] 직접 작성")

    with patch.object(entry, "INTERVAL", timedelta(minutes=minutes)), patch.object(entry._Run, "draft", draft):
        with patch.object(graph, "_save", interrupt):
            run(engine, rid)
        (old, result), = lost
        key = old.dispatch_id
        with engine.connect() as conn:
            t0 = store.get_dispatch(conn, seed.ORG, key)["lease_until"] - entry.INTERVAL
            sibling = conn.scalar(text("SELECT id FROM cards WHERE request_id=:r"), dict(r=rid))
            assert sibling
        with patch.object(jobs, "publish", lambda task, k: published.append(k)):
            for elapsed in range(phase, 1201, 300):
                tick = t0 + timedelta(seconds=elapsed)
                entry.sweep(tick, "worker")
                if published:
                    break
            entry.sweep(tick, "worker")
        assert published and published[0] == key
        with engine.begin() as conn:
            try:
                store.complete(conn, seed.ORG, old, result)
                rejected = False
            except ValueError as exc:
                assert "선점" in str(exc)
                rejected = True
        entry.run_dispatch(key)
        entry.run_dispatch(key)
        with engine.connect() as conn:
            items = sorted((r for r in dispatches(conn, rid) if r["seq"]), key=lambda r:r["seq"])
            cards = list(conn.scalars(text("SELECT id FROM cards WHERE request_id=:r"), dict(r=rid)))
            reviews = conn.scalar(text("SELECT count(*) FROM agent_reviews WHERE incident_id=:r"), dict(r=rid))
            finishes = conn.scalar(text("""SELECT count(*) FROM events WHERE request_id=:r
                    AND action='checked' AND detail ? 'dispatch_status'"""), dict(r=rid))
            states = [r["status"] for r in items]
            attempts = [r["attempt"] for r in items]
            return dict(minutes=minutes, phase_s=phase, delay_s=elapsed, publishes=len(published),
                        late_rejected=rejected, attempts=attempts, states=states, cards=len(cards), reviews=reviews,
                        completions=finishes, sibling_preserved=sibling in cards,
                        recovered=states == ["done","done"] and attempts == [1,2] and sibling in cards
                        and min(len(cards), reviews, finishes) >= 2,
                        duplicate=max(len(cards), reviews, finishes) > 2 or len(published)>1 or attempts[0]>1)


engine = fresh()
rows, summary = [], {}
for minutes in [1,5,10]:
    batch = [case(minutes, n*10) for n in range(30)]
    rows.extend(batch)
    times = [r["delay_s"] for r in batch]
    summary[str(minutes)] = dict(min_s=min(times), mean_s=mean(times), max_s=max(times),
                                 **{k: sum(r[k] for r in batch) for k in ("recovered","duplicate","late_rejected")})
save(rows, summary)
