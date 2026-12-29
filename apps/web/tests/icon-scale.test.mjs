import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { watchIconScale } = await fixture(`export { watchIconScale } from '@/app/iconScale';`, {
  '@capacitor/core': 'export const Capacitor = { isNativePlatform: () => true };',
  '@capacitor/app': 'export const App = { addListener: (name, fn) => { globalThis.appState = fn; } };',
});
function browser(height = 100) {
  const values = new Map(), events = {}, probes = [];
  globalThis.document = {
    hidden: false, documentElement: { style: { setProperty: (k, v) => values.set(k, v), removeProperty: k => values.delete(k) } },
    createElement: () => { const e = { style: {}, setAttribute() {}, getBoundingClientRect: () => ({ height }), remove() { this.removed = true; } }; probes.push(e); return e; },
    body: { append() {} }, addEventListener: (k, fn) => events[k] = fn,
  };
  globalThis.window = { addEventListener: (k, fn) => events[k] = fn };
  return { values, events, probes, height: n => height = n };
}

test('[TEST] 그려진 100px 글자가 130px이면 아이콘도 1.3배예요', () => {
  const b = browser(130); watchIconScale();
  assert.equal(b.values.get('--ui-icon-scale'), '1.3');
  assert.equal(b.values.get('--ui-text-scale'), '1.3');
  assert.match(b.probes[0].style.cssText, /visibility:hidden.*font:100px\/1/);
  assert.equal(b.probes[0].removed, true);
});

test('[TEST] 최대 글자와 작은 글자는 아이콘을 1~1.5배 안에 둬요', () => {
  const b = browser(200); watchIconScale();
  assert.equal(b.values.get('--ui-icon-scale'), '1.5');
  assert.equal(b.values.get('--ui-text-scale'), '2');
  b.height(80); b.events.pageshow(); assert.equal(b.values.size, 0);
  b.height(100); b.events.pageshow(); assert.equal(b.values.size, 0);
});

test('[TEST] 앱 복귀 때 다시 재고 기본 크기로 돌아오면 확대를 풀어요', () => {
  const b = browser(); watchIconScale(); assert.equal(b.values.size, 0);
  document.hidden = true; b.height(130); b.events.visibilitychange();
  assert.equal(b.probes.length, 1);
  document.hidden = false; b.events.visibilitychange();
  assert.equal(b.values.get('--ui-icon-scale'), '1.3');
  b.height(150); appState({ isActive: false }); assert.equal(b.values.get('--ui-icon-scale'), '1.3');
  appState({ isActive: true }); assert.equal(b.values.get('--ui-icon-scale'), '1.5');
  b.height(100); appState({ isActive: true }); assert.equal(b.values.size, 0);
  assert.ok(b.probes.every(p => p.removed));
});
