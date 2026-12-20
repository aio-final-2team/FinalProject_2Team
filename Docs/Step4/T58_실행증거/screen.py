"""[TEST] Headless Chromium에서 같은 출처의 실시간 API 응답 중 필요한 필드만 보여 준다."""
import json
import sys
from playwright.sync_api import sync_playwright
from probe import A, API, B, Test, now

FETCH = """async ([path, token]) => {
  const response = await fetch('/api/v1/' + path, {headers: {Authorization: 'Bearer ' + token}});
  const {card,request,messages,evidence}=await response.json();
  const out={http: response.status,request_id: request.id,status: request.status,messages: messages.length};
  if(card) Object.assign(out, {card_id:card.id,kind:card.kind,card_status:card.status,
    version: card.version, text_length: (card.draft.text||'').length,
    evidence: evidence.length,check_result:card.check_result});
  return out;
}"""


def capture(folder, name, targets):
    test = Test(folder)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1140, "height": 640})
        page.goto(API + "/health")
        page.evaluate("""meta=>{
          document.documentElement.innerHTML='<head><style>body{background:#f1f5f9;color:#132a46;margin:44px;font:20px "Noto Sans CJK KR",sans-serif}h1{font-size:30px}h2{font-size:21px;color:#00675c;margin-top:0}section{background:white;border-left:5px solid #008778;padding:18px 28px;margin:20px 0}pre{font:17px/1.45 "NanumGothicCoding",monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:0}small{color:#435570}</style></head><body><small></small><h1></h1></body>';
          document.querySelector('small').textContent='[TEST]  YUCHION   /   '+meta[0]+'     ·     '+meta[1]+'   KST';
          document.querySelector('h1').textContent='시험용 API 실시간 조회  ·  응답 필드 발췌';
        }""", [test.incident, now()])
        results = []
        for title, path in targets:
            token = test.teacher if path.startswith("cards/") else test.parent
            result = page.evaluate(FETCH, [path, token])
            results.append(dict(path=path, result=result))
            page.evaluate("""([title,path,result])=>{
              const section=document.createElement('section');
              section.innerHTML='<h2></h2><pre></pre>';
              section.querySelector('h2').textContent=title+'   ·   GET /api/v1/'+path;
              section.querySelector('pre').textContent=Object.entries(result)
                .map(([k,v])=>k.padEnd(16)+' '+JSON.stringify(v)).join('\\n');
              document.body.append(section);
            }""", [title, path, result])
        page.screenshot(path=str(folder / (name + ".png")), full_page=True)
        browser.close()
    (folder / (name + ".json")).write_text(json.dumps(dict(tag="[TEST]", incident=test.incident,
        at=now(), responses=results), ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", name, results)


if __name__ == "__main__":
    folder = A if sys.argv[1] == "db" else B
    rows = json.loads((folder / "run.json").read_text())["observations"]
    requests = [r["id"] for r in rows if r["step"] == "submit" and r["http"] == 202]
    if sys.argv[2] == "waiting":
        capture(folder, "waiting", [("처리 상태", "requests/" + requests[1])])
    else:
        cards = {r["id"]: r["cards"][0]["id"] for r in rows if r["step"] == "sql" and r["cards"]}
        titles = ["정기 점검 후 원 요청"] if folder == A else ["시간 초과 원 요청", "응답 재개 후 새 요청"]
        capture(folder, "recheck", [(title, "cards/" + cards[rid]) for title, rid in zip(titles, requests[1:], strict=True)])
