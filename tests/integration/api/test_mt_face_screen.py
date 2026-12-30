"""[TEST] headless Chromium으로 실제 앱의 촬영·올리기·정리·삭제를 확인해요."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_parent_capture_and_enrollment(tmp_path):
    module = os.getenv("PLAYWRIGHT_MODULE")
    if not module:
        pytest.skip("PLAYWRIGHT_MODULE로 Playwright 모듈 경로를 지정해 주세요")
    playwright = Path(module)
    if not playwright.is_file() or not shutil.which("google-chrome"):
        pytest.skip("headless Chromium과 PLAYWRIGHT_MODULE이 필요해요")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = (tmp_path / "vite.log").open("w")
    server = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "--port", str(port), "--strictPort"],
                              cwd=ROOT / "apps/web", stdout=log, stderr=log)
    try:
        for _ in range(100):
            try:
                with urlopen(f"http://127.0.0.1:{port}", timeout=1):
                    break
            except OSError:
                time.sleep(.2)
        shots = Path(os.getenv("MT_FACE_SHOTS_OUT", tmp_path / "shots"))
        shots.mkdir(parents=True, exist_ok=True)
        script = tmp_path / "screen.mjs"
        script.write_text(BROWSER)
        result = subprocess.run(["node", str(script), playwright.as_uri(), str(port), str(shots), os.getenv("MT_FACE_REAL_VIDEO", "")],
                                cwd=ROOT, capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stdout + result.stderr + (tmp_path / "vite.log").read_text()
        print(result.stdout)
    finally:
        server.terminate()
        server.wait(timeout=10)
        log.close()


BROWSER = r"""
import assert from 'node:assert/strict';
const {chromium} = await import(process.argv[2]);
const args=['--no-sandbox','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream'+(process.argv[5]?'':'=device-count=2')];
if(process.argv[5]) args.push('--use-file-for-fake-video-capture='+process.argv[5]);
const browser = await chromium.launch({headless:true, executablePath:'/usr/bin/google-chrome', args});
try {
 const page = await browser.newPage({viewport:{width:390,height:844}});
 const errors=[]; page.on('pageerror', e=>errors.push(e.message));
 await page.addInitScript(()=>{const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);window.facing=[];
  navigator.mediaDevices.getUserMedia=o=>{window.facing.push(o.video.facingMode);return get(o);};});
 const user={id:'parent',role:'parent',display_name:'보호자',org_id:'org',classroom_ids:[],consents_complete:true};
 await page.addInitScript(u=>{sessionStorage.setItem('yuchion.user',JSON.stringify(u));sessionStorage.setItem('yuchion.token','test');},user);
 let state={status:'none',used:0,total:0,updated_at:null}, posts=0, consent=true;
 const mockApi = async route=>{
  const req=route.request(), url=new URL(req.url()); let body={items:[]};
  if(url.pathname.endsWith('/me')) body={user,children:[{id:'kid',display_name:'하늘',classroom_id:'class'}]};
  if(url.pathname.endsWith('/consents')) body={complete:true,items:[{item:'child_face',agreed_at:consent?'2026-12-17':null}]};
  if(url.pathname.endsWith('/face-enrollment')) {
   if(req.method()==='POST') {
    posts++; const raw=req.postDataBuffer().toString('latin1');
    assert.equal((raw.match(/name="files"/g)||[]).length,30);
    assert.equal((raw.match(/filename="capture-/g)||[]).length,30);
    assert.ok(raw.includes('name="slots"')); assert.ok(raw.includes('11-large'));
    state={status:'processing',used:0,total:30,updated_at:'2026-12-17T10:00:00Z'};
    return route.fulfill({status:202,json:{status:'processing'}});
   }
   if(req.method()==='DELETE') {state={status:'none',used:0,total:0,updated_at:null};return route.fulfill({status:204});}
   body=state;
  }
  await route.fulfill({json:body});
 };
 await page.route('**/api/v1/**', mockApi);
 // 모델 대역은 브라우저 네트워크 경계에서만 주입해요. 제품 코드에는 시험용 각도 우회가 없어요.
 await page.route('**/*mediapipe_tasks-vision*', route=>route.fulfill({contentType:'application/javascript',body:`
 export const FilesetResolver={forVisionTasks:async()=>({})};
 export const FaceLandmarker={createFromOptions:async()=>({close(){},detectForVideo(){
  const lm=Array.from({length:455},()=>({x:.5,y:.5}));
  lm[234]={x:.3,y:.5};lm[454]={x:.7,y:.5};lm[10]={x:.5,y:.2};lm[152]={x:.5,y:.8};
  const p=window.testPose||[0,0];lm[1]={x:.5-p[0]*.4,y:.5+p[1]*.3};return {faceLandmarks:[lm]};
 }})};`}));
 const origin='http://127.0.0.1:'+process.argv[3], shots=process.argv[4];
 if(!process.argv[5]) {
 await page.goto(origin+'/parent/children/kid/face-enrollment');
 await page.getByRole('heading',{name:'아이 얼굴 등록',exact:true}).waitFor();
 for(const width of [390,1280]) {
  await page.setViewportSize({width,height:844}); await page.screenshot({path:`${shots}/${width}-intro.png`,fullPage:true});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 }
 await page.setViewportSize({width:390,height:844});
 await page.getByRole('button',{name:'시작',exact:true}).click();
 await page.getByText('화면을 똑바로 봐요',{exact:true}).waitFor();
 await page.screenshot({path:`${shots}/390-center.png`,fullPage:true});
 await page.getByText('6 / 30',{exact:true}).waitFor();
 for(const width of [390,1280]) {
  await page.setViewportSize({width,height:844});await page.screenshot({path:`${shots}/${width}-directions.png`,fullPage:true});
 }
 // 후면으로 바꾸면 처음부터 다시 찍고, 영상은 뒤집지 않고, 별은 문구가 말한 쪽에 떠요.
 const mirrored=()=>page.evaluate(()=>getComputedStyle(document.querySelector('.face-stage video')).transform);
 const swap=page.getByRole('button',{name:'카메라 바꾸기',exact:true});
 assert.equal(await mirrored(),'matrix(-1, 0, 0, 1, 0, 0)');
 await page.setViewportSize({width:390,height:844}); await swap.click();
 await page.getByText('아이 얼굴이 정면으로 보이게 폰을 들어요',{exact:true}).waitFor();
 await page.getByText('6 / 30',{exact:true}).waitFor();
 assert.equal(await mirrored(),'none');
 for(const [name,x,y,right,up] of [['오른쪽',.1,0,1,0],['왼쪽',-.1,0,-1,0],['위',0,.1,0,1],['아래',0,-.1,0,-1]]) {
  await page.evaluate(p=>window.testPose=p,[x,y]);
  await page.getByRole('heading',{name:`폰을 ${name}${name.endsWith('쪽')?'으로':'로'} 옮겨요`,exact:true}).waitFor();
  // 목표 제목은 앞 프레임에도 있을 수 있어요. 모델이 바뀐 자세를 읽은 좌표까지 기다려요.
  await page.waitForFunction(([right,up])=>{
   const t=document.querySelector('.face-rings text'),d=document.querySelector('.face-rings circle[r="6"]');
   if(!t||!d)return false;
   const sign=v=>Math.sign(Math.round(v))+0;
   return sign(t.getAttribute('x')-160)===right && sign(167-t.getAttribute('y'))===up
     && sign(d.getAttribute('cx')-160)===right && sign(160-d.getAttribute('cy'))===up;
  },[right,up],{timeout:5000});
  const [star,dot]=await page.evaluate(()=>{const t=document.querySelector('.face-rings text'),d=document.querySelector('.face-rings circle[r="6"]');
   return [[t.getAttribute('x')-160,167-t.getAttribute('y')],[d.getAttribute('cx')-160,160-d.getAttribute('cy')]];});
  for(const at of [star,dot]) assert.deepEqual(at.map(v=>Math.sign(Math.round(v))+0),[right,up],name);
  if(name==='위') await page.screenshot({path:`${shots}/390-rear.png`,fullPage:true});
 }
 await page.evaluate(()=>window.testPose=[0,0]); await swap.click();
 await page.getByText('화면을 똑바로 봐요',{exact:true}).waitFor();
 await page.getByText('6 / 30',{exact:true}).waitFor();
 assert.equal(await mirrored(),'matrix(-1, 0, 0, 1, 0, 0)');
 assert.deepEqual(await page.evaluate(()=>window.facing),['user','environment','user']);
 for(let b=0;b<12;b++) for(const mag of [.185,.35]) {
  const a=b*Math.PI/6; await page.evaluate(p=>window.testPose=p,[mag*Math.cos(a),-mag*Math.sin(a)]);
  const count=6+b*2+(mag>.2?2:1);
  if(count<30) await page.getByText(`${count} / 30`,{exact:true}).waitFor();
  else await page.getByRole('button',{name:'올리기',exact:true}).waitFor();
 }
 assert.equal(await page.locator('figure img').count(),30);
 assert.ok(await page.evaluate(()=>document.querySelector('video')===null));
 assert.ok(await page.evaluate(()=>!Object.values(sessionStorage).some(v=>v.includes('data:image'))));
 for(const width of [390,1280]) {
  await page.setViewportSize({width,height:844});await page.screenshot({path:`${shots}/${width}-confirm.png`,fullPage:true});
 }
 await page.getByRole('button',{name:'올리기',exact:true}).click();
 await page.getByText('얼굴을 정리하고 있어요',{exact:true}).waitFor(); assert.equal(posts,1);
 await page.screenshot({path:`${shots}/1280-processing.png`,fullPage:true});
 state={status:'ready',used:27,total:30,updated_at:'2026-12-17T10:00:00Z'};
 await page.getByText('27장으로 등록했어요',{exact:true}).waitFor();
 for(const width of [390,1280]) {await page.setViewportSize({width,height:844});await page.screenshot({path:`${shots}/${width}-ready.png`,fullPage:true});}
 await page.getByRole('button',{name:'지우기',exact:true}).click();
 await page.getByRole('button',{name:'지우기 확인',exact:true}).click();
 await page.getByRole('button',{name:'시작',exact:true}).waitFor();
 // 실패·권한 거부·카메라 거부와 연결 밖 아이를 확인해요.
 state={status:'failed',used:10,total:30,updated_at:null};await page.reload();
 await page.getByText('얼굴이 잘 안 보인 사진이 많아요. 밝은 곳에서 다시 찍어 주세요',{exact:true}).waitFor();
 // 카메라가 하나뿐이면 바꾸기 버튼이 없어요.
 await page.evaluate(()=>{const all=navigator.mediaDevices.enumerateDevices.bind(navigator.mediaDevices);
  navigator.mediaDevices.enumerateDevices=async()=>(await all()).filter(d=>d.kind==='videoinput').slice(0,1);});
 await page.getByRole('button',{name:'다시 등록',exact:true}).click();
 await page.getByText('6 / 30',{exact:true}).waitFor(); assert.equal(await swap.count(),0);
 await page.getByRole('button',{name:'취소',exact:true}).click();
 await page.evaluate(()=>navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException('test','NotAllowedError')});
 await page.getByRole('button',{name:'다시 등록',exact:true}).click();
 await page.getByText('카메라를 허용해야 등록할 수 있어요',{exact:true}).waitFor();
 await page.screenshot({path:`${shots}/390-camera-denied.png`,fullPage:true});
 await page.goto(origin+'/parent/children/other/face-enrollment');
 await page.getByText('연결된 아이만 등록할 수 있어요',{exact:true}).waitFor();
 consent=false;await page.goto(origin+'/parent/children/kid/face-enrollment');
 await page.getByRole('link',{name:'자녀 얼굴로 찾기 동의하기'}).waitFor();
 assert.equal(await page.getByRole('button',{name:'시작',exact:true}).count(),0);
 assert.deepEqual(errors,[]);console.log('[TEST] 7 steps, multipart 30 JPEG, poll, delete, permission, consent, front/rear switch, one camera, 390/1280 passed');
 }
 if(process.argv[5]) {
  consent=true;state={status:'none',used:0,total:0,updated_at:null};
  const real=await browser.newPage({viewport:{width:390,height:844}});
  real.on('pageerror', e=>errors.push(e.message));
  await real.addInitScript(u=>{sessionStorage.setItem('yuchion.user',JSON.stringify(u));sessionStorage.setItem('yuchion.token','test');
   const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
   navigator.mediaDevices.getUserMedia=async opts=>{window.testStream=await get(opts);return window.testStream;};},user);
  await real.route('**/api/v1/**',mockApi);
  await real.goto(origin+'/parent/children/kid/face-enrollment');
  await real.getByRole('button',{name:'시작',exact:true}).click();
  await real.waitForFunction(()=>{const p=document.querySelector('.face-page [role=status]');return p && /^([1-9]|[12][0-9]) \/ 30$/.test(p.textContent);},null,{timeout:60000});
  await real.screenshot({path:`${shots}/390-real-model.png`,fullPage:true});
  await real.getByRole('button',{name:'취소',exact:true}).click();
  assert.equal(await real.evaluate(()=>window.testStream.getTracks().every(t=>t.readyState==='ended')),true);
  assert.deepEqual(errors,[]);
  await real.getByRole('button',{name:'시작',exact:true}).click();
  await real.locator('video').waitFor();
  await real.getByRole('link',{name:'← 홈',exact:true}).click();
  await real.getByRole('link',{name:/하늘이 얼굴을 등록하면 반 사진에서 하늘이를 찾아 드려요/}).waitFor();
  assert.equal(await real.evaluate(()=>window.testStream.getTracks().every(t=>t.readyState==='ended')),true);
  console.log('[TEST] real local MediaPipe CPU + virtual video captures; cancel/navigation release camera passed');
 }
} finally {await browser.close();}
"""
