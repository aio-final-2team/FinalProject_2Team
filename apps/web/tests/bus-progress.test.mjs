import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { busProgressNow } = await fixture(`export { busProgressNow } from '@/api/bus';`, {
  '@/api/client': 'export const api = () => {};',
});
const t = (s) => `2026-12-23T08:2${s}+09:00`;
const stop = (arrived_at, estimated_arrival_at) => ({ name: '[TEST]', arrived_at, estimated_arrival_at, mine: false });
// 둘째 정류장(1)에 08:21:00 도착, 셋째(2)는 08:22:00 예정. 서버가 08:21:30에 1.5 자리를 줬어요.
const bus = { progress: 1.5, last_position_at: t('1:30'), stops: [stop(t('0:00'), t('0:00')), stop(t('1:00'), t('1:00')), stop(null, t('2:00')), stop(null, t('3:00'))] };
const at = (s) => Date.parse(t(s));

test('받은 자리에서 다음 정류장 예정 시각까지 고르게 움직여요', () => {
  assert.equal(busProgressNow(bus, at('1:30')), 1.5);
  assert.equal(busProgressNow(bus, at('1:45')), 1.75);
  assert.equal(busProgressNow(bus, at('1:00')), 1.5); // 시계가 앞이어도 뒤로 가지 않아요
});

test('예정 시각을 넘겨도 도착 표시 전에는 다음 정류장을 넘지 않아요', () => {
  assert.equal(busProgressNow(bus, at('2:00')), 1.99);
  assert.equal(busProgressNow(bus, at('5:00')), 1.99);
  const late = { ...bus, last_position_at: t('2:30') }; // 예정 시각이 이미 지난 위치
  assert.equal(busProgressNow(late, at('2:40')), 1.99);
});

test('위치 전·마지막 정류장·예정 시각이 없으면 받은 자리 그대로예요', () => {
  assert.equal(busProgressNow({ ...bus, progress: null }, at('1:45')), null);
  assert.equal(busProgressNow({ ...bus, progress: 3 }, at('3:30')), 3);
  assert.equal(busProgressNow({ ...bus, stops: bus.stops.map((s, i) => (i === 2 ? stop(null, null) : s)) }, at('1:45')), 1.5);
});

test('[TEST] 운행 중 10초, 종료·조회 전 30초로 두 보호자 화면이 함께 바뀌어요', async () => {
  const { busPollInterval } = await fixture(`export { busPollInterval } from '@/api/bus';`, {
    '@/api/client': 'export const api = () => {};',
  });
  assert.equal(busPollInterval({ state: { data: { running: true } } }), 10_000);
  assert.equal(busPollInterval({ state: { data: { running: false } } }), 30_000);
  assert.equal(busPollInterval({ state: {} }), 30_000);
});
