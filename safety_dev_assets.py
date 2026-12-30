"""[TEST] 브라우저 시험의 정적 dist 대신 같은 소스의 Vite 응답만 공급하는 임시 검증 어댑터.
제품 코드와 API 전달은 바꾸지 않는다. 빌드하지 않고 오래된 dist의 영향을 분리한다.
"""
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError
import os,subprocess,time,json
import inspect

ROOT=Path(__file__).resolve().parent
PORT=int(os.environ.get('SAFETY_VITE_PORT','5211'))
VITE=None

def pytest_sessionstart(session):
 global VITE
 if session.config.option.collectonly:return
 web=ROOT/'apps/web'
 dependencies=web/'node_modules'
 if not dependencies.exists():
  cached=Path.home()/'work/yc-mac/nm-f09533d1b224/node_modules'
  if not cached.is_dir():raise RuntimeError('[TEST] Vite 의존성 캐시 없음')
  dependencies.symlink_to(cached,target_is_directory=True)
 # 원래 fixture의 '빌드가 없으면 skip'만 통과한다. 실제 모든 문서·자원은 아래 Vite로 전달한다.
 dist=web/'dist';dist.mkdir(exist_ok=True)
 (dist/'index.html').write_text('<!-- [TEST] source served by Vite, not a production build -->')
 if not hasattr(session.config,'workerinput'):
  log=(ROOT/'safety-vite.log').open('w')
  script=ROOT/'safety-vite.mjs'
  script.write_text('import {createServer} from "./apps/web/node_modules/vite/dist/node/index.js";\nconst server=await createServer('+json.dumps(dict(root=str(web),cacheDir=str(ROOT/'safety-vite-cache'),server=dict(host='127.0.0.1',port=PORT,strictPort=True,hmr=False,fs=dict(allow=[str(ROOT),str(dependencies.resolve())]))))+'); await server.listen();\n')
  VITE=subprocess.Popen(['node',str(script)],cwd=web,stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,NODE_ENV='production'))
  for attempt in range(100):
   if VITE.poll() is not None:raise RuntimeError('[TEST] Vite 시작 실패')
   try:
    with urlopen(f'http://127.0.0.1:{PORT}/',timeout=1) as response:response.read()
    break
   except OSError:time.sleep(.1)
  else:raise RuntimeError('[TEST] Vite 준비 시간 초과')
 from playwright.sync_api import Route
 original_fulfill,original_abort=Route.fulfill,Route.abort
 def asset(route):
  url=urlsplit(route.request.url)
  if url.hostname!='localhost' or url.path.startswith('/api/'):return None
  if url.path=='/@vite/client':
   stub='const styles=new Map(); export function updateStyle(id,content){let s=styles.get(id);if(!s){s=document.createElement("style");s.type="text/css";document.head.appendChild(s);styles.set(id,s)}s.textContent=content} export function removeStyle(id){styles.get(id)?.remove();styles.delete(id)} export const createHotContext=()=>({accept(){},dispose(){},prune(){},invalidate(){},on(){},off(){},send(){},data:{}}); export const injectQuery=(url)=>url;'
   return original_fulfill(route,status=200,body=stub,content_type='application/javascript')
  target=f'http://127.0.0.1:{PORT}' +url.path+('?' + url.query if url.query else '')
  try:
   with urlopen(target,timeout=30) as response:
    return original_fulfill(route,status=response.status,body=response.read(),content_type=response.headers.get('Content-Type','application/octet-stream'))
  except HTTPError as error:
   print('[TEST] asset HTTP error',error.code,url.path,flush=True)
   return original_fulfill(route,status=error.code,body=error.read(),content_type=error.headers.get('Content-Type','text/plain'))
 def fulfill(route,*args,**kwargs):
  url=urlsplit(route.request.url)
  if kwargs.get('path') is not None and url.hostname=='localhost' and not url.path.startswith('/api/'):
   return asset(route)
  return original_fulfill(route,*args,**kwargs)
 def abort(route,*args,**kwargs):
  url=urlsplit(route.request.url)
  if url.hostname=='localhost' and not url.path.startswith('/api/'):
   return asset(route)
  return original_abort(route,*args,**kwargs)
 Route.fulfill,Route.abort=fulfill,abort
 print(f'[TEST] fresh source assets via Vite :{PORT}; no production build',flush=True)

def pytest_sessionfinish(session,exitstatus):
 if VITE is not None:
  VITE.terminate()
  try:VITE.wait(timeout=5)
  except subprocess.TimeoutExpired:VITE.kill()


SCREEN_REPORTS=[]
SELECTED=[]
def pytest_addoption(parser):
 parser.addoption('--safety-screen-group',default='0/1')
def pytest_collection_modifyitems(config,items):
 global SELECTED
 group,total=map(int,config.getoption('--safety-screen-group').split('/'))
 screens=[]
 for item in items:
  names=set(item.fixturenames)
  if 'browser' in names or 'scene' in names or item.path.name=='test_mt_face_screen.py':
   screens.append(item)
 screens.sort(key=lambda item:item.nodeid)
 files=sorted({str(item.path) for item in screens})
 bucket={name:i%total for i,name in enumerate(files)}
 selected=[item for item in screens if bucket[str(item.path)]==group]
 selected_ids={id(item) for item in selected}
 config.hook.pytest_deselected(items=[item for item in items if id(item) not in selected_ids])
 items[:]=selected
 SELECTED=[item.nodeid for item in selected]
 worker=os.environ.get('PYTEST_XDIST_WORKER','master')
 (ROOT/f'screen-selected-{worker}.json').write_text(json.dumps(dict(group=group,total=total,all_screens=len(screens),selected=SELECTED),ensure_ascii=False,indent=2))
 print(f'[TEST] screen group {group+1}/{total}: selected {len(selected)} / {len(screens)}',flush=True)
def pytest_runtest_logreport(report):
 if report.when=='call' or report.failed or report.skipped:
  SCREEN_REPORTS.append(dict(nodeid=report.nodeid,when=report.when,outcome=report.outcome,reason=str(report.longrepr)[:1200] if report.skipped or report.failed else None))
def pytest_terminal_summary(terminalreporter,exitstatus,config):
 data=dict(exitstatus=int(exitstatus),reports=SCREEN_REPORTS)
 worker=os.environ.get('PYTEST_XDIST_WORKER','master')
 (ROOT/f'screen-result-{worker}.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
