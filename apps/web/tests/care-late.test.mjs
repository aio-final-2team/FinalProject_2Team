import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isLate, clockMinutes, kstMinutes, orderMinutes } = await fixture(`export { isLate, clockMinutes, kstMinutes, orderMinutes } from '@/v2/live/careClock';`);

/** 한국 시각 12/23 hh:mm 의 순간 */
const kst = (hm, day = '2026-12-23') => Date.parse(`${day}T${hm}:00+09:00`);
const care = (extra = {}) => ({ status: 'received', created_at: '2026-12-23T08:00:00+09:00', updated_at: '2026-12-23T08:00:00+09:00', ...extra });

test('시각이 지났고 아직 안 끝났으면 지남이에요', () => {
  assert.equal(isLate(care(), '16:00', kst('16:05')), true);
  assert.equal(isLate(care({ status: 'assigned' }), '16:00', kst('21:00')), true);
});

test('시각 전이거나 바로 그 분이면 아직 지남이 아니에요', () => {
  assert.equal(isLate(care(), '16:00', kst('08:50')), false);
  assert.equal(isLate(care(), '16:00', kst('15:59')), false);
  assert.equal(isLate(care(), '16:00', kst('16:00')), false);
});

test('끝났거나 반려한 일은 지남이 아니에요', () => {
  assert.equal(isLate(care({ status: 'completed' }), '16:00', kst('16:05')), false);
  assert.equal(isLate(care({ status: 'rejected' }), '16:00', kst('16:05')), false);
});

test('시각이 없는 투약("점심 식후")은 지났다고 하지 않아요', () => {
  assert.equal(isLate(care(), '점심 식후', kst('21:00')), false);
  assert.equal(isLate(care(), null, kst('21:00')), false);
  assert.equal(clockMinutes('점심 식후'), null);
});

test('오늘 접수한 일만 시각을 견줘요(다른 날 접수는 몇 일 건지 알 수 없어요)', () => {
  assert.equal(isLate(care({ created_at: '2026-12-22T08:00:00+09:00' }), '08:30', kst('09:00')), false);
});

test('한국 시각은 밤 12시를 넘기면 날짜가 바뀐 것으로 센다', () => {
  assert.equal(kstMinutes(Date.parse('2026-12-23T15:30:00Z')), 30); // KST 12/24 00:30
  assert.equal(isLate(care(), '16:00', Date.parse('2026-12-23T15:30:00Z')), false); // 12/24 00:30: 오늘 접수 아님
});

test('어제 부탁한 오늘 약도 시각이 지나면 지남이에요', () => {
  const c = care({ created_at: '2026-12-22T20:00:00+09:00', care_date: '2026-12-23' });
  assert.equal(isLate(c, '12:30', kst('13:00')), true);
  assert.equal(isLate(care({ care_date: '2026-12-24' }), '12:30', kst('13:00')), false);
});

test('줄 세우기는 하나로 정해지는 시각만 읽어요', () => {
  assert.equal(orderMinutes('12:30'), 750);
  assert.equal(orderMinutes('오후 2시 30분'), 870);
  assert.equal(orderMinutes('오전 10시 반'), 630);
  assert.equal(orderMinutes('12시 30분'), 750);
  assert.equal(orderMinutes('오후 12시'), 720);
  for (const t of ['2시', '오전 10시와 오후 2시', '4시 10분 전', '오후 4시 10분 전', '2시간마다', '점심 먹은 뒤', '', null]) assert.equal(orderMinutes(t), null, String(t));
});
