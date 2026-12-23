import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { KEYBOARD_GAP, keyboardOpen, baseAfterTurn, createTabHider } = await fixture(
  `export { KEYBOARD_GAP, keyboardOpen, baseAfterTurn, createTabHider } from '@/app/keyboard';`);

test('입력칸에 커서가 있고 화면이 크게 줄면 키보드가 올라온 거예요', () => {
  assert.equal(keyboardOpen(839, 527, true), true);
  assert.equal(keyboardOpen(839, 839 - KEYBOARD_GAP, true), false);
  assert.equal(keyboardOpen(839, 527, false), false);
});

test('글 쓰다 폰을 돌리면 화면 긴 변과 짧은 변의 차이만큼 평소 높이를 옮겨요', () => {
  assert.equal(baseAfterTurn(839, false, false, 915, 412), 839);
  assert.equal(baseAfterTurn(839, false, true, 915, 412), 336);
  assert.equal(baseAfterTurn(336, true, false, 915, 412), 839);
  assert.equal(baseAfterTurn(100, false, true, 915, 412), 0);
  // 돌린 뒤 세로 키보드(높이 527)가 가로에서 열린 걸로 잘못 보이지 않아요
  assert.equal(keyboardOpen(baseAfterTurn(839, false, true, 915, 412), 336, true), false);
  assert.equal(keyboardOpen(baseAfterTurn(839, false, true, 915, 412), 150, true), true);
});

function root() {
  const attrs = new Set();
  return { attrs, setAttribute: (k) => attrs.add(k), removeAttribute: (k) => attrs.delete(k) };
}

test('탭 막대 숨김은 숨기는 화면이 모두 닫혀야 풀려요', () => {
  const r = root(), { hide } = createTabHider(r);
  const a = hide(), b = hide();
  assert.deepEqual([...r.attrs], ['data-hide-tabs']);
  a();
  assert.deepEqual([...r.attrs], ['data-hide-tabs']);
  b();
  assert.equal(r.attrs.size, 0);
});

test('같은 화면이 두 번 닫아도 한 번만 세요', () => {
  const r = root(), { hide } = createTabHider(r);
  const a = hide(), b = hide();
  a(); a();
  assert.equal(r.attrs.size, 1);
  b();
  assert.equal(r.attrs.size, 0);
});
