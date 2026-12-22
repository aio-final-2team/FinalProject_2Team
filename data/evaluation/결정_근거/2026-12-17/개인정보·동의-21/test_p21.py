import json
from pathlib import Path
from sqlalchemy import text
from app.mock import seed
from tests.integration.api.conftest import _login
from tests.integration.db.test_documents_t20 import upload


def test_scopes(db_client,seeded_db):
    a,b,d=[_login(db_client,x) for x in ("teacher01","teacher02","director01")]
    star,sun=str(seed.CLASS_STAR),str(seed.CLASS_SUN)
    rows=[]
    for name,actor,fields in [("plain",a,{"classroom_ids":star}),("brackets",a,{"classroom_ids[]":star}),
                              ("both",d,{"classroom_ids":star,"classroom_ids[]":sun}),("none",a,{}),("failed",a,{})]:
        r=upload(db_client,actor,name+(".hwp" if name=="failed" else ".txt"),"[TEST] 안내 "+name,**fields)
        assert r.status_code==202,r.text
        doc=r.json()["document"]
        with seeded_db.connect() as c:
            count=c.scalar(text("SELECT count(*) FROM documents WHERE id=:id"),{"id":doc["id"]})
        status=[db_client.get("/api/v1/documents/"+doc["id"],headers=h).status_code for h in (a,b)]
        rows.append(dict(name=name,scope=sorted({star:"star",sun:"sun"}[x] for x in doc["classroom_ids"]),
                         ingest=doc["ingest_status"],stored=count,read=status))
    Path("p21.json").write_text(json.dumps(rows,indent=2))
