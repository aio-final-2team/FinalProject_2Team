import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { daysBefore, spanOf, SPAN } = await fixture(`export * from '@/v2/live/pastDays';`);

const open = (...a) => daysBefore(...a).filter((d) => !d.closed).map((d) => d.date);

test('지난 알림장 날짜는 주말과 원 쉬는 날을 빼고 세요', () => {
  /* 12/28 월: 25일(휴일)과 26·27일(주말)을 건너뛴다 */
  assert.deepEqual(open('2026-12-28', 3, SPAN, new Set(['2026-12-25', '2026-12-26', '2026-12-27'])), ['2026-12-24', '2026-12-23', '2026-12-22']);
});
test('쉬는 평일도 표시해 돌려줘서 그날 보낸 알림장을 찾을 수 있어요', () => {
  assert.deepEqual(daysBefore('2026-12-28', 1, SPAN, new Set(['2026-12-24', '2026-12-25'])), [
    { date: '2026-12-25', closed: true }, { date: '2026-12-24', closed: true }, { date: '2026-12-23', closed: false }]);
});
test('쉬는 날을 읽지 못한 구간은 주말만 빼고, 읽은 데까지만 보여요', () => {
  assert.deepEqual(open('2026-12-28', 2, SPAN, new Set()), ['2026-12-25', '2026-12-24']);
  assert.deepEqual(open('2026-12-28', 5, 0, new Set()), []);
});
test('더 보기를 눌러도 원 일정은 60일씩만 더 읽어요', () => {
  assert.equal(spanOf(5), 1); assert.equal(spanOf(30), 1); assert.equal(spanOf(35), 2); assert.equal(spanOf(60), 2);
});
