"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from datetime import date,timedelta
import json,time
from statistics import median
from unittest.mock import patch
from sqlalchemy import text
from app.mock import seed
from app.core import photos as rules,users
from app.modules.photos import photos

def test_measure(seeded_db):
    start=date(2026,1,1)
    with seeded_db.begin() as c:
        for i in range(93):
            c.execute(text("INSERT INTO meal_photos(org_id,meal_date,main_dish,storage_path,media_type,size_bytes) VALUES (:org,:day,'[TEST] 급식','[TEST].jpg','image/jpeg',1) ON CONFLICT DO NOTHING"),dict(org=seed.ORG,day=start+timedelta(days=i)))
    user=users.get_user(seed.PARENT);rows=[]
    for window in (31,62,93):
        end=start+timedelta(days=window-1)
        from app.core.errors import ApiError
        try:photos.meals(user,start,end);accepted=True
        except ApiError:accepted=False
        samples=[]
        with patch.object(photos,'check_range',lambda a,b:None):
            for _ in range(5):
                t=time.perf_counter();result=photos.meals(user,start,end);samples.append(round((time.perf_counter()-t)*1000,3))
        size=len(json.dumps(result,ensure_ascii=False,default=str,separators=(',',':')).encode())
        rows.append(dict(days=window,current_accepted=accepted,items=len(result['items']),json_bytes=size,ms=samples,median_ms=median(samples)))
    try:photos.meals(user,start,start-timedelta(days=1));reversed_rejected=False
    except ApiError:reversed_rejected=True
    assert [r['current_accepted'] for r in rows]==[True,True,False] and reversed_rejected
    assert [r['items'] for r in rows]==[31,62,93]
    save(dict(strength='측정(실제 경로)',cases=rows,reversed_rejected=reversed_rejected,extended_query='validation bypass only; SQL and serialization unchanged'))
