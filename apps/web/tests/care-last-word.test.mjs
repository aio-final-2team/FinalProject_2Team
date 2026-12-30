import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { careSaid, careWas, careSaidShort } = await fixture(`export { careSaid, careWas, careSaidShort } from '@/api/care';`);
const care = (last_word) => ({ type: 'pickup', last_word });
const said = (extra) => ({ message_id: 2, body: '버스 태워 주세요', sent_at: '2026-12-30T12:19:06+09:00', differs: true, edited_after: [], ...extra });

test('어긋났거나 아직 못 읽은 마지막 글은 칸보다 먼저예요', () => {
  assert.equal(careSaid(care(said())).body, '버스 태워 주세요');
  assert.equal(careSaid(care(said({ differs: null }))).body, '버스 태워 주세요');
});

test('어긋나지 않는다고 읽었거나 이어 쓴 글이 없으면 칸 그대로예요', () => {
  assert.equal(careSaid(care(said({ differs: false }))), null);
  assert.equal(careSaid(care(null)), null);
  assert.equal(careSaid(care(undefined)), null);
});

test('글 뒤에 칸을 고쳤으면 그 전 내용이라고 하지 않아요', () => {
  assert.equal(careWas(care(said())), '그 전에 고른 내용');
  assert.equal(careWas(care(said({ edited_after: ['pickup_name'] }))), '지금 칸에 적힌 내용');
});

test('목록에는 긴 글의 앞부분만 보여요', () => {
  assert.equal(careSaidShort('버스\n태워  주세요'), '“버스 태워 주세요”');
  assert.equal(careSaidShort('가'.repeat(120)), `“${'가'.repeat(90)}…”`);
});
