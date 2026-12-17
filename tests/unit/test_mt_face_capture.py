"""[TEST] 실제 화면이 쓰는 시간·방향 판정을 Node에서 실행해요."""
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]


def test_capture_requires_stable_complete_directions():
    source = ROOT / "apps/web/src/features/face/capture.ts"
    compiler = ROOT / "apps/web/node_modules/typescript/lib/typescript.js"
    if not shutil.which("node") or not compiler.is_file():
        pytest.skip("화면 시험은 Node와 apps/web npm ci가 필요해요")
    script = r"""
const fs = require('node:fs'), assert = require('node:assert/strict');
const ts = require(process.argv[1]);
const code = ts.transpileModule(fs.readFileSync(process.argv[2], 'utf8'), {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022}}).outputText;
const mod = {exports:{}}; new Function('exports','module',code)(mod.exports, mod);
const {Capture, slotOf, pose} = mod.exports;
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
"""
    result = subprocess.run(["node", "-e", script, str(compiler), str(source)], cwd=ROOT,
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
