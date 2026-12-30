import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';

const appFeel = await readFile(new URL('../src/v2/live/AppFeel.tsx', import.meta.url), 'utf8');
const native = await readFile(new URL('../src/app/native.ts', import.meta.url), 'utf8');

test('선생님 화면의 헤더 뒤로와 왼쪽 밀기가 같은 초안 확인을 써요', () => {
  assert.match(appFeel, /const dirty = \(\) =>/);
  assert.match(appFeel, /askBeforeLeaving\(go, back\)/);
  assert.match(appFeel, /\.hd \.back:not\(:disabled\)/);
  assert.match(appFeel, /e\.preventDefault\(\);\s*e\.stopImmediatePropagation\(\)/);
  assert.match(appFeel, /쓰던 글을 지우고 나갈까요\?/);
  assert.match(appFeel, /계속 쓰기/);
  assert.match(appFeel, /지우고 나가기/);
});

test('네이티브 뒤로 버튼은 초안 확인이 취소하면 화면을 이동하지 않아요', () => {
  assert.match(native, /dispatchEvent\(new Event\("yuchion:back", \{ cancelable: true \}\)\)/);
  assert.match(native, /if \(guarded\) return;[\s\S]*?window\.history\.back\(\)/);
  assert.match(appFeel, /useSheetBack\(ask, \(\) => setAsk\(false\)\)/);
  assert.match(appFeel, /if \(busyScreen\(\)\) return;/);
});
