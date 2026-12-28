import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isTodayKST } = await fixture(`export { isTodayKST } from '@/v2/live/when';`);
test('[TEST] W-25 금일 09:00의 표시가 달라도 사진과 첫 상담은 한국 날짜로 센다', () => {
  const now = Date.parse('2026-12-29T09:00:00+09:00');
  assert.ok(isTodayKST('2026-12-28T15:00:00Z', now));
  assert.ok(!isTodayKST('2026-12-28T14:59:59Z', now));
  assert.ok(!isTodayKST('금일 09:00', now));
});
