"""[TEST] 연결을 쥔 채 사용자를 확인하는 일을 여러 스레드로 몰아 실패 수와 시간을 재요.

이 파일을 tests/integration/db/test_tmp_pool_probe.py로 복사해 시험 DB에서 돌린 뒤 지워요.
"전"은 users.get_user(seed.TEACHER), "후"는 users.get_user(seed.TEACHER, c)로 재요. 결과는 POOL_OUT(기본 pool.jsonl)에 덧붙여요.
"""
import json, os, time
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import text
from app.core import db, users
from app.mock import seed

@pytest.mark.parametrize("size,threads", [("5", 8), ("5", 14), ("5", 40), ("25", 40)])
def test_probe(seeded_db, monkeypatch, size, threads):
    monkeypatch.undo()
    monkeypatch.setenv("DB_POOL_SIZE", size)
    db.get_engine.cache_clear()
    real = db.get_engine()
    monkeypatch.setattr(db, "get_engine", lambda: real)
    waits, failed = [], []
    def one(i):
        t = time.monotonic()
        try:
            with db.transaction() as c:
                c.execute(text("SELECT count(*) FROM requests")).scalar()
                assert users.get_user(seed.TEACHER, c)  # "전"을 잴 때는 c를 빼요
        except Exception as e:
            failed.append(type(e).__name__)
        waits.append(time.monotonic() - t)
    start = time.monotonic()
    with ThreadPoolExecutor(threads) as pool:
        list(pool.map(one, range(threads * 5)))
    real.dispose()
    with open(os.getenv("POOL_OUT", "pool.jsonl"), "a") as f:
        f.write(json.dumps(dict(max_conn=int(size) + 10, threads=threads, jobs=threads * 5, total_s=round(time.monotonic() - start, 1),
                                longest_s=round(max(waits), 1), failed=len(failed), kinds=sorted(set(failed)))) + "\n")
