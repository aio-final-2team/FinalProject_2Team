"""[TEST] 선생님은 가린 그림의 의심 줄만 바로잡고 이미 확인한 장부는 보존해요."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
import json
import math
from zipfile import ZipFile
import pdfplumber
from PIL import Image
import pytest
from sqlalchemy import text
from app.core import jobs, media, page_images, users
from app.core.db import transaction
from app.core.errors import ApiError
from app.mock import seed
from app.modules.documents import documents, event_jobs, menu_jobs, menu_check, reading_review
from tests.integration.db.test_doc_compare import BASE, headers, upload
from tests.unit.test_page_images import pdf

@pytest.fixture
def notice(db_client, seeded_db, monkeypatch, tmp_path):
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    queued = []
    monkeypatch.setattr(jobs, "dispatch", lambda kind, job, *a, **k: queued.append(job))
    doc = upload(db_client, "## [TEST] 안내\n- 소풍: 2027-01-07\n다른 줄은 그대로", rooms=[seed.CLASS_STAR])
    data = pdf()
    page_images.store(doc, data, ["김하늘", "하늘"])
    path = media.path(f"_document_pages/{doc}.zip")
    with ZipFile(path) as archive:
        entries = {n: archive.read(n) for n in archive.namelist()}
    entries["read.json"] = json.dumps(dict(doubt=[dict(page=1, text="- 소풍: 2027-01-07", score=.2, box=dict(top=.13,bottom=.21,left=.1,right=.8))], marks=[dict(page=1,kind="unverified"),dict(page=2,kind="text_only")])).encode()
    entries["unread.json"] = b"[2]"
    with ZipFile(path, "w") as archive:
        for n, value in entries.items():
            archive.writestr(n, value)
    queued.clear()
    return doc, queued, data

def test_agree_disappears_and_second_decision_conflicts(db_client, seeded_db, notice):
    doc, _, _ = notice
    url = f"{BASE}/documents/{doc}"
    review = db_client.get(url, headers=headers(seed.TEACHER)).json()["document"]["reading_review"]
    assert len(review["lines"]) == 1 and len(review["notes"]) == 1
    assert db_client.get(url, headers=headers(seed.PARENT)).json()["document"]["reading_review"] is None
    response = db_client.post(url+"/reading/0", headers=headers(seed.TEACHER), json={"text": None})
    assert response.status_code == 200 and response.json()["reading_review"]["lines"] == [], response.text
    assert db_client.post(url+"/reading/0", headers=headers(seed.TEACHER), json={"text": None}).status_code == 409
    with seeded_db.connect() as conn:
        detail = conn.execute(text("SELECT detail FROM events WHERE detail->>'document_id'=:doc AND detail ? 'reading_decision'"),dict(doc=doc)).scalar_one()
    assert detail["page"] == 1 and "소풍" not in json.dumps(detail,ensure_ascii=False)

@pytest.mark.parametrize("key", [seed.TEACHER_OTHER, seed.PARENT, seed.NEIGHBORHOOD_PARENT])
def test_other_class_and_parent_cannot_open_or_decide(db_client, notice, key):
    doc, _, _ = notice
    for suffix in ("/reading/0/image", "/reading/0"):
        r = db_client.get(f"{BASE}/documents/{doc}"+suffix,headers=headers(key)) if suffix.endswith("image") else db_client.post(f"{BASE}/documents/{doc}"+suffix,headers=headers(key),json={"text":None})
        assert r.status_code in (403,404)

def test_correction_requeues_and_preserves_confirmed_rows(db_client, seeded_db, notice, monkeypatch):
    doc, queued, _ = notice
    with seeded_db.begin() as conn:
        conn.execute(text("INSERT INTO org_events(org_id,document_id,title,date,status,evidence,confirmed_by,confirmed_at) VALUES (:org,:doc,'[TEST] 확인함','2027-01-07','confirmed','{}',:user,now())"),dict(org=seed.ORG,doc=doc,user=seed.DIRECTOR))
        conn.execute(text("INSERT INTO menu_book(org_id,document_id,day,meal,status,confirmed_by,confirmed_at) VALUES (:org,:doc,'2027-01-07','점심','confirmed',:user,now())"),dict(org=seed.ORG,doc=doc,user=seed.DIRECTOR))
    r=db_client.post(f"{BASE}/documents/{doc}/reading/0",headers=headers(seed.TEACHER),json={"text":"- 소풍: 2027-01-08"})
    assert r.status_code==200 and len(queued)==3,r.text
    with seeded_db.connect() as conn:
        body=conn.scalar(text("SELECT content FROM document_chunks WHERE document_id=:doc"),dict(doc=doc))
        assert body=="## [TEST] 안내\n- 소풍: 2027-01-08\n다른 줄은 그대로"
        assert conn.scalar(text("SELECT count(*) FROM org_events WHERE document_id=:doc AND status='confirmed'"),dict(doc=doc))==1
        assert conn.scalar(text("SELECT count(*) FROM menu_book WHERE document_id=:doc AND status='confirmed'"),dict(doc=doc))==1
    from app.modules.documents import answer, menu_questions
    from app.modules.orchestration import store
    monkeypatch.setattr(answer,"graph_enabled",lambda:True)
    monkeypatch.setattr(menu_check,"extract",lambda **k:[dict(day=__import__('datetime').date(2027,1,8),meal="점심",dishes=[],legend={},evidence={},status="pending")])
    monkeypatch.setattr(menu_questions,"refresh",lambda *a:None)
    monkeypatch.setattr(store,"complete",lambda *a:None)
    menu_jobs.run(dict(org_id=seed.ORG,source_id=doc),None)
    with transaction() as conn:
        event_jobs.save(conn,seed.ORG,doc,[])
        assert conn.scalar(text("SELECT count(*) FROM menu_book WHERE document_id=:doc AND status='confirmed'"),dict(doc=doc))==1
        assert conn.scalar(text("SELECT count(*) FROM menu_book WHERE document_id=:doc AND status='pending'"),dict(doc=doc))==1
        assert conn.scalar(text("SELECT count(*) FROM org_events WHERE document_id=:doc AND status='confirmed'"),dict(doc=doc))==1

def test_image_uses_saved_mask_and_private_cache(db_client, notice, monkeypatch):
    doc, _, data=notice
    with pdfplumber.open(BytesIO(data)) as pdfdoc:
        chars=[c for c in pdfdoc.pages[0].chars if 60<c["top"]<75 and c["text"].strip()]
    monkeypatch.setattr(pdfplumber,"open",lambda *a,**k:pytest.fail("[TEST] original PDF must not be reopened"))
    r=db_client.get(f"{BASE}/documents/{doc}/reading/0/image",headers=headers(seed.TEACHER))
    assert r.status_code==200 and "private" in r.headers["cache-control"]
    image=Image.open(BytesIO(r.content))
    top=int((.13-.03)*1112)
    for c in chars:
        box=tuple(fn(v) for fn,v in zip((math.ceil,math.ceil,math.floor,math.floor),(c["x0"]*200/72,c["top"]*200/72-top,c["x1"]*200/72,c["bottom"]*200/72-top)))
        assert image.crop(box).getextrema()[0][0]>=245

def test_concurrent_decisions_only_one_wins(notice):
    doc,_,_=notice
    user=users.get_user(seed.TEACHER)
    def decide(_):
        try:
            reading_review.decide(user,doc,0,None)
            return 200
        except ApiError as error:
            return error.status
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(decide,range(2)))==[200,409]

def test_superseded_and_deleted_document_hide_review(db_client, seeded_db, notice):
    doc,_,_=notice
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET status='superseded' WHERE id=:doc"),dict(doc=doc))
    assert db_client.get(f"{BASE}/documents/{doc}",headers=headers(seed.DIRECTOR)).json()["document"]["reading_review"] is None
    assert db_client.get(f"{BASE}/documents/{doc}/reading/0/image",headers=headers(seed.DIRECTOR)).status_code==409
    with seeded_db.begin() as conn:
        conn.execute(text("UPDATE documents SET ingest_status='failed' WHERE id=:doc"),dict(doc=doc))
    documents.discard_failed(users.get_user(seed.DIRECTOR),doc)
    assert not media.path(f"_document_pages/{doc}.zip").exists()
