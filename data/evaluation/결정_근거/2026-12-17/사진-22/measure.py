"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from datetime import datetime,timedelta,timezone
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text
from app.mock import seed
from app.modules.photos import class_photos as cp

def test_measure(seeded_db):
    ids={};now=datetime.now(timezone.utc)
    with seeded_db.begin() as c:
        for i in range(120):
            pid=uuid4();age=i+1;ids[pid]=age
            c.execute(text("INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status,created_at) VALUES (:id,:org,:room,:teacher,'2026-12-17',:path,'image/jpeg',1,repeat('a',64),'processing',:created)"),dict(id=pid,org=seed.ORG,room=seed.CLASS_STAR,teacher=seed.TEACHER,path=f'[TEST]/{pid}.jpg',created=now-timedelta(minutes=age,seconds=1)))
        for age in (0,1440,1441):
            pid=uuid4();ids[pid]=age
            c.execute(text("INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status,created_at) VALUES (:id,:org,:room,:teacher,'2026-12-17',:path,'image/jpeg',1,repeat('a',64),'processing',:created)"),dict(id=pid,org=seed.ORG,room=seed.CLASS_STAR,teacher=seed.TEACHER,path=f'[TEST]/{pid}.jpg',created=now-timedelta(minutes=age,seconds=1)))
    with patch.object(cp,'_active',return_value=False):selected=cp.pending()
    chosen=[ids[x] for x in selected if x in ids]
    assert len(chosen)==100 and chosen==list(range(120,20,-1))
    # Hypothetical waits use the same explicitly defined arrival and completion times, no task delivery.
    rows=[]
    for wait in (1,5,10):
        candidates=[i for i in range(120) if not (i<30 and wait>=8)][:100]
        # First 30 deliveries complete at minute 8; others never complete.
        duplicates=sum(i<30 and wait<8 for i in candidates)
        rows.append(dict(wait_minutes=wait,selected=len(candidates),duplicates=duplicates,remaining_after_day=90,selected_indices=candidates))
    # Check age exclusions and consent retry gate independently.
    with patch.object(cp,'_active',return_value=True),patch.object(cp.ports,'consent',return_value=([],[],lambda p:type('Consent',(),{'ai_allowed':False})())):
        denied=cp.pending()
    assert not denied
    save(dict(strength='측정(가상 분포)',current_selected_ages=chosen,excluded_age_edges={str(a):a not in chosen for a in (0,1440,1441)},cases=rows,consent_denied_selected=len(denied),virtual_schedule='120 simultaneous uploads; first 30 complete at minute 8; retries also fail for the other 90; one sweep at wait + 1 second; cap 100; predetermined id order',external_deliveries=0))
