import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';

/* 화면 코드가 브라우저 기능을 쓰면 안드로이드 앱 설명서(AndroidManifest)에도 그 권한이 있어야 한다.
   없으면 웹에서는 되는데 앱에서만 허용을 묻지도 않고 막힌다(통학버스 위치가 그랬다). */
const walk = (dir) => readdirSync(dir).flatMap((n) => {
  const p = join(dir, n);
  return statSync(p).isDirectory() ? walk(p) : /\.tsx?$/.test(n) ? [p] : [];
});
const src = walk('src').map((f) => readFileSync(f, 'utf8')).join('\n');
const manifest = readFileSync('android/app/src/main/AndroidManifest.xml', 'utf8');

const NEEDS = [
  ['navigator.geolocation', ['ACCESS_FINE_LOCATION', 'ACCESS_COARSE_LOCATION']],
  ['getUserMedia', ['CAMERA', 'RECORD_AUDIO']],
];

for (const [api, perms] of NEEDS) {
  test(`${api}를 쓰면 앱 설명서에 ${perms.join('·')} 권한이 있어요`, () => {
    if (!src.includes(api)) return;
    for (const p of perms) assert.match(manifest, new RegExp(`android\\.permission\\.${p}"`));
  });
}
