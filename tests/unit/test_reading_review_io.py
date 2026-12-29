"""[TEST] 자료 응답 기본값과 zip의 읽는 범위만 확인해요."""
from datetime import date
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile
import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from app.api.routes import resources
from app.core import media
from app.modules.documents import reading_review


def test_parent_detail_keeps_null_and_nested_defaults(monkeypatch):
    doc=uuid4()
    row=dict(id=doc,title="[TEST]",display_title=None,doc_type="notice",visibility="all",classroom_ids=[],effective_from=date(2027,1,1),effective_to=None,status="active",ingest_status="succeeded",supersedes_id=None,conflicts=[],chunk_count=1,error=None,chunks=[])
    service=SimpleNamespace(in_scope=lambda *a:row,view=lambda row,**k:row,menu_review=lambda *a:None,event_review=lambda *a:None,withdraw_info=lambda *a:None,comparison=lambda *a:dict(checking=[dict(index=0,line=1,value="[TEST]")]))
    monkeypatch.setattr(resources.backend,"documents",service)
    route=next(r for r in resources.router.routes if getattr(r,"path",None)=="/documents/{document_id}" and "GET" in r.methods)
    app=FastAPI()
    app.include_router(resources.router,prefix="/api/v1")
    app.dependency_overrides[route.dependant.dependencies[0].call]=lambda:SimpleNamespace(role="parent")
    result=TestClient(app).get(f"/api/v1/documents/{doc}")
    assert result.status_code==200,result.text
    body=result.json()["document"]
    assert body["reading_review"] is None and body["checking"][0]["changed"] is False


def test_view_and_image_read_only_needed_zip_entries(tmp_path,monkeypatch):
    doc=uuid4()
    path=tmp_path/"[TEST].zip"
    output=BytesIO()
    Image.new("RGB",(20,40),"white").save(output,"JPEG")
    data=dict(doubt=[dict(page=1,text="[TEST]",score=.2,box=None)],marks=[])
    with ZipFile(path,"w") as archive:
        archive.writestr("read.json",json.dumps(data))
        archive.writestr("1.jpg",output.getvalue())
        archive.writestr("2.jpg",b"[TEST] must not read")
    monkeypatch.setattr(media,"path",lambda _:path)
    monkeypatch.setattr(reading_review,"_allowed",lambda *a:None)
    read=[]
    original=ZipFile.read
    def take(self,name,*args,**kwargs):
        read.append(name)
        return original(self,name,*args,**kwargs)
    monkeypatch.setattr(ZipFile,"read",take)
    user=SimpleNamespace(role="teacher")
    assert reading_review.view(user,dict(id=doc,status="active",ingest_status="succeeded"))["lines"][0]["text"]=="[TEST]"
    assert read==["read.json"]
    read.clear()
    assert reading_review.image(user,doc,0).startswith(b"\xff\xd8")
    assert read==["read.json","1.jpg"]


def test_duplicate_positions_use_page_anchors_and_box_order():
    data=dict(doubt=[dict(page=1,text="[TEST] 앞줄"),dict(page=2,text="## [TEST] 둘째   "),dict(page=2,text="| 준비물 | 물통 |   ")])
    chunks=[dict(id=1,content="[TEST] 앞줄\n| 준비물 | 물통 |"),dict(id=2,content="## [TEST] 둘째\n| 준비물 | 물통 |")]
    reading_review._positions(data,chunks)
    assert [d["target"] for d in data["doubt"]]==[[1,0],[2,0],[2,1]]
    same=dict(doubt=[dict(page=1,text="준비물: 물통",box=dict(top=.8)),dict(page=1,text="준비물: 물통",box=dict(top=.2))])
    reading_review._positions(same,[dict(id=3,content="준비물: 물통\n준비물: 물통")])
    assert [d["target"] for d in same["doubt"]]==[[3,1],[3,0]]


def test_unresolved_duplicate_does_not_guess():
    data=dict(doubt=[dict(page=2,text="준비물: 물통")])
    reading_review._positions(data,[dict(id=1,content="준비물: 물통\n준비물: 물통")])
    assert "target" not in data["doubt"][0]


def test_page_note_says_what_to_compare(tmp_path,monkeypatch):
    path=tmp_path/"[TEST].zip"
    with ZipFile(path,"w") as archive:
        archive.writestr("read.json",json.dumps(dict(doubt=[],marks=[dict(page=2,kind="differs"),dict(page=0,kind="text_only")])))
    monkeypatch.setattr(media,"path",lambda _:path)
    monkeypatch.setattr(reading_review,"_allowed",lambda *a:None)
    row=dict(id=uuid4(),status="active",ingest_status="succeeded")
    assert reading_review.view(SimpleNamespace(role="teacher"),row)==dict(lines=[],notes=[
        "2쪽은 빠지거나 다르게 옮긴 곳이 있을 수 있어요. 원문과 한번 견줘 봐 주세요.","이 자료는 글자만 읽었어요. 원문을 봐 주세요."])
    assert reading_review.view(SimpleNamespace(role="teacher"),row,hidden={2})["notes"]==["이 자료는 글자만 읽었어요. 원문을 봐 주세요."]
