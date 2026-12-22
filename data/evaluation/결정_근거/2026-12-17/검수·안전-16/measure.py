import json,re
from agents.graphs.answer import _verified_evidence
rows=[]
for n in range(1,11):
    first=f"{n}일은 현장 학습이에요."
    last=f"버스는 {n+8}시에 출발해요."
    content=first+"\n물통을 챙겨 주세요.\n"+last
    chunk=dict(chunk_id=n,content=content,score=1.0)
    for kind,quote in [("연속",first+" 물통을  챙겨 주세요."),("불연속",first+"\n"+last),
                       ("틀림",first+f"\n버스는 {n+9}시에 출발해요.")]:
        item=dict(chunk_id=n,quote=quote)
        index={("document",str(n)):chunk}
        hits,valid=_verified_evidence([item],index,strict=True)
        assert bool(hits)==valid
        rows.append(dict(kind=kind,content=content,quote=quote,id_only=("document",str(n)) in index,
                         contiguous=re.sub(r"\s+","",quote) in re.sub(r"\s+","",content),product=valid))
result={k:dict(false_accept=sum(r[k] and r["kind"]=="틀림" for r in rows),
               missed=sum(not r[k] and r["kind"]!="틀림" for r in rows))
        for k in ("id_only","contiguous","product")}
print(json.dumps(dict(result=result,cases=rows),ensure_ascii=False,indent=2))
