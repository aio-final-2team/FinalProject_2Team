"""[TEST] 공용 시험 DB 래퍼에서만 실행해요."""
import json
import os
from pathlib import Path


def save(rows, summary):
    folder = Path(os.environ.get('EVIDENCE_OUT', str(Path(__file__).parent)))
    if folder.name != '화면-16':
        folder = folder / '화면-16'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'results.json').write_text(json.dumps(dict(commit='ad2958df', summary=summary, cases=rows), ensure_ascii=False, indent=2) + '\n')
    print('[TEST] 화면-16 결과 저장')


def test_review_paging(seeded_db):
    from app.mock import seed
    from time import perf_counter_ns
    from statistics import median
    from fastapi.testclient import TestClient
    from tests.integration.api.test_a_review_api import prepare, URL
    from tests.integration.db.test_cards import auth
    from app.main import app
    
    engine = seeded_db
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
