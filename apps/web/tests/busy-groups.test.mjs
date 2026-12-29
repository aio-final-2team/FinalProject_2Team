import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { busyAlarms, busyChanges } = await fixture(`export * from '@/domain/busyGroups';`);
const b = (id, day, s, e, kind = 'class') => ({ id, user_id: 'u', kind, start_at: `${day}T${s}:00+09:00`, end_at: `${day}T${e}:00+09:00` });
const [alarm, other] = busyAlarms([b(3, '2027-01-05', '09:30', '12:00'), b(1, '2027-01-04', '09:30', '12:00'), b(2, '2027-01-04', '13:00', '14:00', 'duty')]);

test('시각과 종류가 같은 날들은 한 줄로 묶어요', () => {
  assert.deepEqual([alarm.start, alarm.end, alarm.days], ['09:30', '12:00', [{ date: '2027-01-04', ids: [1] }, { date: '2027-01-05', ids: [3] }]]);
  assert.equal(other.kind, 'duty');
});

test('바뀐 날짜만 만들고 지워요', () => {
  assert.deepEqual(busyChanges(alarm, { start: '09:30', end: '12:00', kind: 'class', dates: ['2027-01-05', '2027-01-06'] }), { add: ['2027-01-06'], remove: [{ id: 1, after: null }] });
  assert.deepEqual(busyChanges(null, { start: '09:30', end: '12:00', kind: 'class', dates: ['2027-01-06'] }), { add: ['2027-01-06'], remove: [] });
});

test('시각을 바꾸면 새로 만든 날의 옛것만 지우게 표시해요', () => {
  assert.deepEqual(busyChanges(alarm, { start: '10:00', end: '12:00', kind: 'class', dates: ['2027-01-04'] }), { add: ['2027-01-04'], remove: [{ id: 1, after: '2027-01-04' }, { id: 3, after: null }] });
});

const { isOff, offDates, setOffDates, withOff } = await fixture(`export * from '@/domain/busyGroups';`);
test('꺼 둔 시간은 지난 날과 이미 켜진 날을 빼고 목록에 남아요', () => {
  const off = setOffDates([], alarm, ['2027-01-01', '2027-01-04', '2027-01-08']);
  const row = withOff([alarm], off, '2027-01-03').find(isOff);
  assert.deepEqual([row.start, row.days], ['09:30', [{ date: '2027-01-08', ids: [] }]]);
  assert.equal(withOff([], off, '2027-02-01').length, 0);
  assert.deepEqual(offDates(setOffDates(off, alarm, []), alarm), []);
});
