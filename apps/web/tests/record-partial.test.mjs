import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { saveEach, partialLine } = await fixture(`export { saveEach, partialLine } from '@/v2/live/saveEach';`);

test('한 아이가 실패해도 나머지는 저장하고, 저장된 아이와 못 한 아이를 나눠 줘요', async () => {
  const sent = [];
  const r = await saveEach(['a', 'b', 'c'], async (id) => { sent.push(id); if (id === 'b') throw new Error('x'); });
  assert.deepEqual(sent, ['a', 'b', 'c']);
  assert.deepEqual(r, { done: ['a', 'c'], failed: ['b'] });
});

test('못 한 아이만 다시 보내면 이미 저장된 아이에게 또 남기지 않아요', async () => {
  const sent = [];
  let down = true;
  const post = async (id) => { sent.push(id); if (id === 'b' && down) throw new Error('x'); };
  const first = await saveEach(['a', 'b', 'c'], post);
  down = false;
  const second = await saveEach(first.failed, post);
  assert.deepEqual(sent, ['a', 'b', 'c', 'b']);
  assert.deepEqual(second, { done: ['b'], failed: [] });
});

test('안내 문구는 저장된 수와 못 한 아이 이름을 말해요', () => {
  assert.equal(partialLine(0, []), null);
  assert.equal(partialLine(2, ['하준']), '2명은 저장했어요. 저장하지 못한 아이: 하준. 쓴 글은 그대로 있어요. 다시 누르면 못 한 아이만 저장해요.');
  assert.match(partialLine(0, ['가', '나', '다', '라']), /^저장하지 못한 아이: 가, 나 외 2명\./);
});
