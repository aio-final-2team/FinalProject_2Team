"""[TEST] 실제 화면이 쓰는 시간·방향 판정을 Node에서 실행해요."""
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]


LOAD = r"""
const fs = require('node:fs'), assert = require('node:assert/strict');
const ts = require(process.argv[1]);
const code = ts.transpileModule(fs.readFileSync(process.argv[2], 'utf8'), {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022}}).outputText;
const mod = {exports:{}}; new Function('exports','module',code)(mod.exports, mod);
const {Capture, slotOf, pose, ringPoint, directionName, guideBin} = mod.exports;
"""


def run_node(script):
    source = ROOT / "apps/web/src/features/face/capture.ts"
    compiler = ROOT / "apps/web/node_modules/typescript/lib/typescript.js"
    if not shutil.which("node") or not compiler.is_file():
        pytest.skip("화면 시험은 Node와 apps/web npm ci가 필요해요")
    result = subprocess.run(["node", "-e", LOAD + script, str(compiler), str(source)], cwd=ROOT,
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_capture_requires_stable_complete_directions():
    run_node(r"""
assert.equal(slotOf(0.119,0), null); assert.equal(slotOf(0.701,0), null);
assert.deepEqual(slotOf(0.12,0), {bin:0, level:0});
assert.deepEqual(slotOf(0.25,0), {bin:0, level:1});
assert.equal(slotOf(NaN,0), null);
const points = (dx=0,dy=0) => {
  const lm = Array.from({length:455}, () => ({x:.5,y:.5}));
  lm[234]={x:.3,y:.5}; lm[454]={x:.7,y:.5};
  lm[10]={x:.5,y:.2}; lm[152]={x:.5,y:.8}; lm[1]={x:.5-dx*.4,y:.5+dy*.3}; return lm;
};
assert.ok(Math.abs(pose(points(.2,.3)).yaw-.2)<1e-9);
assert.ok(Math.abs(pose(points(.2,.3)).pitch-.15)<1e-9);
const c = new Capture(); let t=0, last;
const step = (lm=points(),dt=50) => (last=c.step([lm],1280,t+=dt));
assert.equal(c.step([],1280,t).message,'얼굴이 안 보여요');
assert.equal(c.step([points(),points()],1280,t).message,'한 사람만 화면에 나오게 해요');
assert.equal(c.step([points()],200,t).message,'조금 더 가까이 와요');
const large=points(); large[234].x=0; large[454].x=1;
assert.equal(c.step([large],1280,t).message,'조금만 멀리 가요');
for(let n=0;n<45;n++) step();
assert.equal(c.count,6);
step(points(.185,0)); step(points(.185,0));
c.step([],1280,t+=50); step(points(.185,0));
assert.equal(c.count,6, '얼굴을 놓친 동안 머문 시간을 이어 세지 않아요');
for(let b=0;b<12;b++) for(const mag of [.185,.35]) {
  const a=b*Math.PI/6, p=points(mag*Math.cos(a),-mag*Math.sin(a));
  for(let n=0;n<8;n++) step(p);
}
assert.equal(c.count,30); assert.equal(c.slots.size,24);
for(let n=0;n<10;n++) step(points(.35,0)); assert.equal(c.count,30);
assert.ok(!JSON.stringify(c).includes('data:image'));
console.log('[TEST] capture temporal, mirror, 30 slots, face loss, size checks passed');
""")


def test_rear_star_message_and_phone_move_fill_the_same_slot():
    """머리는 가만히 두고 폰만 옮겨요. 입체 얼굴 점을 폰 위치에서 다시 찍은 좌표로 부호를 확인해요."""
    run_node(r"""
// 아이는 +z를 보고 있어요(cm). x는 보호자가 화면을 볼 때 오른쪽, y는 위예요.
const head = {1:[0,0,10], 234:[-7,0,0], 454:[7,0,0], 10:[0,9,5], 152:[0,-9,5]};
const dot = (a,b) => a.reduce((s,v,i)=>s+v*b[i],0);
// 폰을 오른쪽 right도, 위 up도 옮기고 얼굴을 계속 가운데로 봐요.
const photo = (right, up) => {
  const a=right*Math.PI/180, e=up*Math.PI/180;
  const back=[Math.sin(a)*Math.cos(e), Math.sin(e), Math.cos(a)*Math.cos(e)];
  const r=[Math.cos(a),0,-Math.sin(a)], u=[-Math.sin(a)*Math.sin(e), Math.cos(e), -Math.cos(a)*Math.sin(e)];
  const lm=Array.from({length:455},()=>({x:.5,y:.5}));
  for (const [i,p] of Object.entries(head)) { const depth=45-dot(p,back); lm[i]={x:.5+dot(p,r)/depth, y:.5-dot(p,u)/depth}; }
  return lm;
};
const ready = () => { const c=new Capture(true); let t=0; const step=(r,u)=>c.step([photo(r,u)],1280,t+=50); let f;
  for(let n=0;n<45;n++) f=step(0,0); assert.equal(c.count,6); return {c,step,f}; };
const only = (c, bin) => { for(let b=0;b<12;b++) if(b!==bin) ['small','large'].forEach(s=>c.slots.add(`${b}-${s}`)); };
for (const [name, right, up] of [['오른쪽',1,0],['왼쪽',-1,0],['위',0,1],['아래',0,-1]]) {
  const {c,step}=ready();
  const bin=[0,3,6,9].find(b=>directionName(guideBin(b,true))===name); only(c,bin);
  const f=step(0,0);
  assert.equal(f.target.bin,bin); assert.ok(f.message.startsWith(`폰을 ${name}`), f.message);
  const star=ringPoint(bin*Math.PI/6,100,true);
  assert.deepEqual([star.x-160, 160-star.y].map(v=>Math.sign(Math.round(v))+0),[right,up],`${name} 별 자리`);
  for(let deg=0;deg<=55;deg+=.5) step(right*deg,up*deg);
  assert.ok(c.slots.has(`${bin}-small`)&&c.slots.has(`${bin}-large`),`${name} 칸이 차야 해요`);
}
// 보호자처럼 흰 점이 별에 닿게 폰을 옮기면 24칸이 모두 차요.
const {c,step}=ready(); let right=0, up=0, f=step(0,0);
for(let n=0;n<4000 && c.count<30;n++) {
  const want=f.target.level?.33:.19, a=f.target.bin*Math.PI/6;
  const star=ringPoint(a,want,true), now=ringPoint(Math.atan2(-f.y,f.x),Math.hypot(f.x,f.y),true);
  right+=12*(star.x-now.x); up+=12*(now.y-star.y); f=step(right,up);
}
assert.equal(c.count,30);
// 전면은 별이 거울 화면의 고개 방향과 같아요.
assert.ok(ringPoint(Math.PI/2,100,false).y<160 && guideBin(3,false)===3);
""")
