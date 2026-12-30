import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isLate, clockMinutes, kstMinutes, careOrder } = await fixture(`export { isLate, clockMinutes, kstMinutes, careOrder } from '@/v2/live/careClock';`);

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

test('[TEST] W-12 맡긴 시각만 쓰고 자유 글은 입력 순서로 먼저 확인해요', () => {
  const items = [{pickup_time:'15:30', sort_minute:930}, {medication_time:'오후 간식 후'},
    {medication_time:'오전 간식 후', sort_minute:null}, {medication_time:'하원 말고 점심'},
    {medication_time:'오전 10시 반', sort_minute:630}];
  assert.deepEqual(items.map(careOrder), [930, -1, -1, -1, 630]);
  assert.equal(careOrder({sort_minute:0}), 0);
});

test('[TEST] 서버가 읽은 오전 시각으로 지남을 판단해요', () => {
  for (const [time, minute] of [['오전 10시', 600], ['오전 11시', 660]]) {
    assert.equal(isLate(care({sort_minute: minute}), time, kst('14:00')), true);
    assert.equal(isLate(care({sort_minute: minute}), time, kst('09:00')), false);
  }
  assert.equal(isLate(care({sort_minute: 0}), '오전 12시', kst('00:01')), true);
});

test('[TEST] 할 날짜를 모르면 목록 분류 날짜가 오늘이어도 지남으로 보지 않아요', () => {
  assert.equal(isLate(care({date_unclear:true,care_date:'2026-12-23'}), '16:00', kst('17:00')), false);
});
