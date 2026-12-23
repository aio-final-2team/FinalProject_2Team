import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';

/* 화면 위에 덮이는 창(aria-modal)을 직접 그리는 파일은 뒤로 가기(안드로이드 뒤로 버튼)로 그 창만 닫히게 useSheetBack을 써야 한다.
   안 쓰면 앱에서 뒤로 버튼이 창 대신 화면을 나가거나 앱을 내려놓는다. 공용 Sheet는 이미 안에서 쓴다. */
const walk = (dir) => readdirSync(dir).flatMap((name) => {
  const path = join(dir, name);
  return statSync(path).isDirectory() ? walk(path) : path.endsWith('.tsx') ? [path] : [];
});

test('aria-modal 창을 직접 그리는 파일은 창마다 뒤로 가기로 닫혀요', () => {
  /* 한 파일에 창이 둘이면 useSheetBack도 둘이어야 한다(하나만 있으면 다른 창은 뒤로 버튼이 화면을 나가 버린다) */
  const missing = walk('src')
    .map((file) => {
      const src = readFileSync(file, 'utf8');
      return { file: file.replaceAll('\\', '/'), modals: (src.match(/aria-modal=/g) ?? []).length, backs: (src.match(/useSheetBack\(/g) ?? []).length };
    })
    .filter((f) => f.modals > f.backs);
  assert.deepEqual(missing, []);
});
