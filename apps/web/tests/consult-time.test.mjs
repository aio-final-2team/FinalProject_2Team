import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { confirmedLine } = await fixture(
  `export { confirmedLine } from '@/v2/parent/consultTime';`);

const at = (hm) => `2026-12-29T${hm}:00+09:00`;
const slot = (extra = {}) => ({ period: { start: at('14:00'), end: at('14:30') }, room: '상담실', mode: 'in_person', ...extra });
const LABEL = '12월 29일(화) 오후 2:00 ~ 2:30';

test('대면이면 장소까지 말해요', () => {
  assert.equal(confirmedLine(slot(), LABEL), `${LABEL} · 상담실로 상담이 확정됐어요.`);
});

test('화상으로 바뀌면 상담실을 말하지 않고 화상이라고 말해요', () => {
  const text = confirmedLine(slot({ mode: 'video' }), LABEL);
  assert.equal(text, `${LABEL} 화상으로 상담이 확정됐어요.`);
  assert.ok(!text.includes('상담실'));
});

test('방식 값이 없던 옛 예약은 지금처럼 장소로 말해요', () => {
  assert.equal(confirmedLine(slot({ mode: undefined }), LABEL), `${LABEL} · 상담실로 상담이 확정됐어요.`);
});

