"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from io import BytesIO
from threading import Lock,Semaphore,Event
from types import SimpleNamespace
import time
from uuid import uuid4
from sqlalchemy import text
from PIL import Image
from agents.photos import faces
from app.mock import seed
from app.modules.photos import class_photos as cp

def test_measure(seeded_db,monkeypatch,tmp_path):
    b=BytesIO();Image.new('RGB',(16,12),'blue').save(b,'PNG');data=b.getvalue()
    monkeypatch.setenv('PHOTO_AI_BACKEND','insightface');rows=[]
    for concurrency in (1,2):
        active=peak=0;guard=Lock()
        class Model:
            def get(self,image):
                nonlocal active,peak
                with guard:active+=1;peak=max(peak,active)
                time.sleep(.01)
                with guard:active-=1
                return []
        monkeypatch.setattr(faces,'_model',lambda _:Model())
        if concurrency==2:monkeypatch.setattr(faces,'_INFER_LOCK',Semaphore(2))
        t=time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as ex:list(ex.map(faces.detect,[data]*20))
        rows.append(dict(inference_slots=concurrency,photos=20,seconds=round(time.perf_counter()-t,4),peak=peak))
    entered=Event();release=Event();pid=uuid4();path=tmp_path/'photo.png';path.write_bytes(data)
    with seeded_db.begin() as c:
        c.execute(text("INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status) VALUES (:id,:org,:room,:teacher,'2026-12-17','[TEST].png','image/png',1,repeat('a',64),'processing')"),dict(id=pid,org=seed.ORG,room=seed.CLASS_STAR,teacher=seed.TEACHER))
    monkeypatch.setattr(cp,'_active',lambda *a:False)
    monkeypatch.setattr(cp.media,'path',lambda _:path)
    def blocked(data):entered.set();assert release.wait(10);return []
    monkeypatch.setattr(cp.rules,'detect',blocked)
    with ThreadPoolExecutor(max_workers=1) as ex:
        future=ex.submit(cp.run,pid);assert entered.wait(10)
        try:
            with seeded_db.begin() as c:
                c.execute(text("SET LOCAL lock_timeout='1s'"));t=time.perf_counter();cp.lock_org(c,seed.ORG)
                lock_ms=round((time.perf_counter()-t)*1000,3)
                c.execute(text("UPDATE class_photos SET status='removed' WHERE id=:id"),dict(id=pid))
        finally:release.set()
        future.result(timeout=10)
    assert [r['peak'] for r in rows]==[1,2]
    save(dict(strength='측정(가상 분포)',cases=rows,org_lock_acquired_while_detector_waiting=True,org_lock_ms=lock_ms,ai_backend='10ms response stub; no real inference',lock_path='shared pre-inference path, legacy post-processing branch'))
