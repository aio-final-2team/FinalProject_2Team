import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/* 폰(터치 화면)에서는 파일을 끌어다 놓을 수 없으니 "끌어다 놓아도 돼요" 안내를 보이지 않는다 */
test('끌어다 놓기 안내는 마우스가 있는 화면에서만 보여요', () => {
  const tsx = readFileSync('src/v2/live/ConsultV2.tsx', 'utf8');
  const css = readFileSync('src/v2/v2.css', 'utf8');
  assert.match(tsx, /<span className="cs-dragtip">[^<]*끌어다 놓아도 돼요<\/span>/);
  assert.match(css, /@media \(hover:\s*none\)\s*\{[^}]*\.cs-dragtip\s*\{\s*display:\s*none/);
});
