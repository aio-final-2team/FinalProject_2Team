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


from time import perf_counter_ns
from statistics import median
from fastapi.testclient import TestClient
from tests.integration.api.test_a_review_api import prepare, URL
from tests.integration.db.test_cards import auth
from app.main import app

engine = fresh()
wanted = {str(prepare()) for _ in range(200)}
assert len(wanted) == 200
client = TestClient(app)
header = auth(seed.TEACHER)


def page(**kw):
    return client.get(URL, headers=header, params=dict(kind="needs_info", classroom_id=str(seed.CLASS_STAR), **kw))


initial = page()
assert initial.status_code == 200, initial.text[:200]
assert len(initial.json()["items"]) == 20 and page(size=101).status_code == 422
rows = []
for repeat, order in enumerate(((10,20,100),(20,100,10),(100,10,20)), 1):
    for size in order:
        times, ids, lengths = [], [], []
        for n in range(1, 200//size+1):
            start = perf_counter_ns()
            response = page(page=n, size=size)
            times.append(round((perf_counter_ns()-start)/1e6, 3))
            lengths.append(len(response.content))
            data = response.json()
            assert data["total"] == 200 and len(data["items"]) == size
            ids.extend(r["id"] for r in data["items"])
        assert len(ids) == 200 and set(ids) == wanted
        rows.append(dict(repeat=repeat, size=size, requests=len(times), unique=len(set(ids)),
                         ms=times, bytes=lengths, total_ms=round(sum(times),3)))
save(rows, {size:dict(requests=200//size, median_total_ms=median(r["total_ms"] for r in rows if r["size"]==size),
                     median_first_ms=median(r["ms"][0] for r in rows if r["size"]==size),
                     first_bytes=next(r["bytes"][0] for r in rows if r["size"]==size))
            for size in order})
