"""[TEST] 고정된 A 기준판의 제한된 조건만 대조해요."""
import json
from pathlib import Path

def save(data):
    Path(__file__).with_name('results.json').write_text(json.dumps(dict(commit='ad2958df', **data), ensure_ascii=False, indent=2)+'\n')

from datetime import date
from uuid import uuid4
from sqlalchemy import text
from app.mock import seed
from app.modules.documents import search

def test_measure(seeded_db):
    groups={'common':[], 'star':[seed.CLASS_STAR], 'sun':[seed.CLASS_SUN], 'both':[seed.CLASS_STAR,seed.CLASS_SUN], 'staff':[]}
    ids={}
    with seeded_db.begin() as c:
        for name,rooms in groups.items():
            did=c.scalar(text("INSERT INTO documents(org_id,title,doc_type,source,status,ingest_status,content_sha256,is_virtual,visibility) VALUES (:org,:name,'notice','uploaded','active','succeeded',:sha,true,:visibility) RETURNING id"),dict(org=seed.ORG,name='[TEST] '+name,sha=uuid4().hex*2,visibility='staff' if name=='staff' else 'parents'))
            ids[did]=name
            c.execute(text("INSERT INTO document_chunks(document_id,org_id,chunk_index,content) VALUES (:doc,:org,0,'[TEST] 나들이')"),dict(doc=did,org=seed.ORG))
            for room in rooms:c.execute(text('INSERT INTO document_classrooms(document_id,org_id,classroom_id) VALUES (:doc,:org,:room)'),dict(doc=did,org=seed.ORG,room=room))
    rows=[]
    for user,label in ((seed.PARENT,'one_class'),(seed.PARENT_OTHER,'two_classes')):
        for room,name in ((None,'all'),(seed.CLASS_STAR,'star'),(seed.CLASS_SUN,'sun')):
            try:
                with seeded_db.connect() as c: found=search.active_chunks(c,seed.ORG,['notice'],room,date(2026,12,17),guardian=user)
                names=sorted({ids[r['document_id']] for r in found if r['document_id'] in ids});status=200
            except Exception as e:
                from app.core.errors import ApiError
                if not isinstance(e,ApiError):raise
                names=[];status=e.status_code if hasattr(e,'status_code') else e.status
            rows.append(dict(guardian=label,room=name,status=status,found=names))
    assert rows[0]['found']==['both','common','star']
    assert rows[3]['found']==['both','common','star','sun']
    assert rows[2]['status']==404
    save(dict(strength='측정(실제 경로)',cases=rows))
