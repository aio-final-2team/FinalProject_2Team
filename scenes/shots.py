"""[TEST] python shots.py <웹 폴더> <출력 폴더>. 두 쪽의 같은 글·붙여 넣은 줄바꿈·쪽 안내·여백을 본다. 만든 그림과 가짜 응답만 쓴다."""
import sys
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import json,os,socket,subprocess,time,urllib.request
from urllib.parse import unquote,urlsplit
from playwright.sync_api import sync_playwright,expect
here=Path(__file__).parent; root=Path(sys.argv[1]).resolve(); out=Path(sys.argv[2]).resolve(); out.mkdir(parents=True,exist_ok=True)
with ZipFile(here/'synthetic200.zip') as z: picture=z.read('1.jpg')
crop=(here/'sample-crop.jpg').read_bytes()
(root/'.scene-preview.html').write_text('<!doctype html><html lang="ko"><head><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,"><title>[TEST] 자료 확인</title></head><body><div class="v2 v2-in"><div class="scr"><div id="root" style="display:contents"></div></div></div><script type="module" src="/.scene-preview.tsx"></script></body></html>')
(root/'.scene-preview.tsx').write_text("""import {createRoot} from "react-dom/client";
import {QueryClient,QueryClientProvider} from "@tanstack/react-query";
import {MemoryRouter,Routes,Route} from "react-router";
import DocumentV2 from "./src/v2/live/DocumentV2";
import DocUploadSheet from "./src/v2/live/DocUploadSheet";
import "./src/styles/index.css"; import "./src/v2/v2.css";
const sheet=new URLSearchParams(location.search).get("surface")==="sheet";
const client=new QueryClient({defaultOptions:{queries:{retry:false}}});
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/documents/demo"]}><Routes><Route path="/documents/:id" element={sheet?<DocUploadSheet classroomId="star" onClose={()=>{}} onDone={()=>{}}/>:<DocumentV2/>}/></Routes></MemoryRouter></QueryClientProvider>);
""")
log=(out/'server.log').open('w')
server=subprocess.Popen(['node',str(root/'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','4776','--strictPort'],cwd=root,env=dict(os.environ,VITE_API_BASE_URL=''),stdout=log,stderr=subprocess.STDOUT)
results=[]
NOTES=['3쪽은 빠지거나 다르게 옮긴 곳이 있을 수 있어요. 원문과 한번 견줘 봐 주세요.','4쪽은 글자만 읽었어요. 원문을 봐 주세요.']
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=True)
  for surface in ('detail','sheet'):
   for width in (390,1280):
    context=browser.new_context(viewport=dict(width=width,height=900),reduced_motion='reduce')
    page=context.new_page(); errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda e:errors.append(e.text) if e.type=='error' else None)
    review=dict(lines=[dict(id='0',page=1,text='[TEST] 준비물은 물통이에요.',has_box=True),dict(id='1',page=2,text='[TEST] 준비물은 물통이에요.',has_box=False)],notes=list(NOTES))
    sent=[]
    doc=dict(id='demo',title='[TEST] 안내.pdf',display_title='[TEST] 소풍 안내',doc_type='notice',status='active',ingest_status='succeeded',effective_from='2027-01-01',effective_to=None,classroom_ids=['star'],chunk_count=1,chunks=[dict(index=0,location='[TEST] 안내',content='[TEST] 소풍은 1월 7일이에요.\n[TEST] 준비물은 물통이에요.',suspicious=False)],conflicts=[],comparison='done',open_conflicts=0,menu_review=None,event_review=dict(state='empty',rows=[]),reading_review=review)
    def route(r):
     url=r.request.url; method=r.request.method
     if '/reading/' in url and url.endswith('/image'):
      r.fulfill(status=200,content_type='image/jpeg',body=crop if '/reading/0/' in url else picture); return
     if '/reading/' in url and method=='POST':
      ident=url.rsplit('/',1)[1]; data=r.request.post_data_json; sent.append((ident,data.get('text')))
      review['lines']=[line for line in review['lines'] if line['id']!=ident]
      if data.get('text'): doc['chunks'][0]['content']=data['text']+'\n[TEST] 준비물은 물통이에요.'
      r.fulfill(json=dict(reading_review=review)); return
     if '/audience' in url: r.fulfill(json=dict(audience=dict(document_id='demo',classrooms=[],chunks=[],confirmed_count=0,proposed_count=0,reconfirm_needed=False))); return
     if '/documents' in url: r.fulfill(json=dict(document=doc,items=[doc])); return
     r.fulfill(json=dict(items=[]))
    page.route('**/api/v1/**',route)
    def font(r):
     path=Path(unquote(urlsplit(r.request.url).path).removeprefix('/@fs'))
     assert path.suffix=='.woff2' and path.resolve().is_relative_to((root/'node_modules').resolve())
     r.fulfill(body=path.read_bytes(),content_type='font/woff2')
    page.route('**/@fs/**/*.woff2',font)
    # 서버 응답 준비는 브라우저가 같은 로컬 주소를 다시 여는 것으로 확인해요.
    deadline=time.monotonic()+15
    while True:
     try: page.goto(f'http://127.0.0.1:4776/.scene-preview.html?surface={surface}',wait_until='networkidle'); break
     except Exception:
      if time.monotonic()>deadline: raise
    if surface=='sheet':
     page.get_by_label('자료 파일 고르기').set_input_files(dict(name='[TEST] 안내.txt',mimeType='text/plain',buffer=b'[TEST] notice'))
     page.locator('input[type=date]').fill('2027-01-01')
     page.get_by_role('button',name='올리기',exact=True).click()
    section=page.get_by_role('region',name='그림과 다를 수 있는 곳')
    expect(section.get_by_role('heading',name='그림과 다를 수 있는 곳 2군데')).to_be_visible()
    page.wait_for_function("[...document.querySelectorAll('section[aria-label=\"그림과 다를 수 있는 곳\"] img')].length===2 && [...document.querySelectorAll('section[aria-label=\"그림과 다를 수 있는 곳\"] img')].every(i=>i.complete&&i.naturalWidth>0)")
    def record(state):
     overflow=page.evaluate('Math.max(0,document.documentElement.scrollWidth-innerWidth)')
     assert overflow==0 and not errors,(surface,width,state,overflow,errors)
     buttons=section.get_by_role('button').all() if section.count() else []
     for b in buttons:
      bounds=b.bounding_box()
      if bounds: assert bounds['height']>=44,(state,b.inner_text(),bounds)
     page.screenshot(path=str(out/f'{surface}-{width}-{state}.png'),full_page=True)
     results.append(dict(surface=surface,width=width,state=state,horizontal_overflow=overflow,console_errors=list(errors)))
    pads=page.evaluate("(()=>{const s=document.querySelector('section[aria-label=\"그림과 다를 수 있는 곳\"]'),l=s.querySelector('li');return [getComputedStyle(s).padding,getComputedStyle(l).padding]})()")
    assert pads==['16px','12px'],pads
    record('two')
    if width==390:
     page.evaluate("document.documentElement.dataset.theme='dark'"); record('dark'); page.evaluate("document.documentElement.dataset.theme='light'")
    section.get_by_role('button',name='고치기',exact=True).last.click()
    box=section.get_by_role('textbox',name='2쪽 고칠 글'); box.fill('[TEST] 준비물은\n물통과 수건이에요.')
    assert box.input_value()=='[TEST] 준비물은 물통과 수건이에요.',box.input_value()
    section.get_by_role('button',name='저장',exact=True).click()
    expect(section.get_by_role('heading',name='그림과 다를 수 있는 곳 1군데')).to_be_visible(); record('one')
    section.get_by_role('button',name='맞아요',exact=True).click()
    expect(section.get_by_role('heading')).to_have_count(0)
    for note in NOTES: expect(section.get_by_text(note,exact=True)).to_be_visible()
    assert sent==[('1','[TEST] 준비물은 물통과 수건이에요.'),('0',None)],sent
    record('notes')
    context.close()
  browser.close()
 (out/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
 print('[TEST] '+json.dumps(dict(captures=len(results),horizontal_overflow=0,console_errors=0),ensure_ascii=False))
finally:
 server.terminate(); server.wait(timeout=10); log.close()
 for name in ('.scene-preview.html','.scene-preview.tsx'):
  (root/name).unlink(missing_ok=True)
