"""[TEST] 가짜 그림 모델→실제 적재·조각화→세 의심 줄 정정. 모델 API는 부르지 않아요."""
import base64
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile
from PIL import Image
from sqlalchemy import text
from agents import page_read
from app.core import media, jobs
from app.mock import seed
from app.modules.documents import answer, embedding
from tests.integration.db.test_doc_compare import BASE, headers


def test_real_upload_normal_title_and_repeated_table_line(db_client,seeded_db,monkeypatch,tmp_path):
    images=[]
    for color in ("white","lightblue"):
        output=BytesIO()
        Image.new("RGB",(400,400),color).save(output,"JPEG")
        images.append(output.getvalue())
    texts=["## [TEST] 첫째\n[TEST] 평소 줄   \n| 준비물 | 물통 |  \n", "## [TEST] 둘째   \n| 준비물 | 물통 |   \n[TEST] 다른 줄"]
    class FakeModel:
        def __init__(self,*a,**kw):
            pass
        def json(self,system,user):
            raw=base64.b64decode(user[1]["image_url"]["url"].split(",",1)[1])
            assert user[1]["image_url"]["detail"]=="high"
            return {"text":texts[images.index(raw)]}
    def probabilities(pages,questions):
        if "diff" not in questions:
            return {}  # 자리를 못 받은 줄은 원래 글 그대로 의심 줄로 남아요.
        return {"diff":.4,"0":.9,"1":.2,"2":.9} if pages[0]==images[0] else {"diff":.4,"0":.2,"1":.2,"2":.9}
    monkeypatch.setattr(media,"settings",replace(media.settings,media_dir=str(tmp_path)))
    monkeypatch.setattr(answer,"graph_enabled",lambda:True)
    monkeypatch.setattr(page_read,"OpenAIModel",FakeModel)
    monkeypatch.setattr(page_read.jev,"probabilities",probabilities)
    monkeypatch.setattr(page_read.page_images,"pages",lambda *a,**k:images)
    monkeypatch.setattr(jobs,"dispatch",lambda *a,**k:None)
    monkeypatch.setattr(embedding,"index_document",lambda *a:None)
    result=db_client.post(BASE+"/documents",headers=headers(seed.DIRECTOR),files={"file":("[TEST].pdf",b"[TEST] provider fixture","application/pdf")},data=dict(doc_type="notice",visibility="all",effective_from="2027-01-01"))
    assert result.status_code==202,result.text
    doc=result.json()["document"]["id"]
    assert result.json()["document"]["ingest_status"]=="succeeded"
    review=result.json()["document"]["reading_review"]["lines"]
    assert [(r["page"],r["text"]) for r in review]==[(1,"[TEST] 평소 줄   "),(2,"## [TEST] 둘째   "),(2,"| 준비물 | 물통 |   ")]
    for line,value in zip(review,["[TEST] 고친 줄","[TEST] 고친 둘째","| 준비물 | 모자 |"]):
        response=db_client.post(f"{BASE}/documents/{doc}/reading/{line['id']}",headers=headers(seed.DIRECTOR),json={"text":value})
        assert response.status_code==200,response.text
    with seeded_db.connect() as conn:
        chunks=conn.execute(text("SELECT location,content FROM document_chunks WHERE document_id=:doc ORDER BY chunk_index"),dict(doc=doc)).all()
    assert chunks==[("[TEST] 첫째","## [TEST] 첫째\n[TEST] 고친 줄\n| 준비물 | 물통 |"),("[TEST] 고친 둘째","## [TEST] 고친 둘째\n| 준비물 | 모자 |\n[TEST] 다른 줄")]
    with ZipFile(media.path(f"_document_pages/{doc}.zip")) as archive:
        import json
        assert all(r["resolved"] for r in json.loads(archive.read("read.json"))["doubt"])
